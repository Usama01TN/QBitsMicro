# coding=utf-8
"""
Demo window for FuseButtonWidget: the original usage example plus a control panel for every option.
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
    from .fusebutton import FuseButtonWidget
except:
    from fusebutton import FuseButtonWidget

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
    ControlPanel class: one row per FuseButtonWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: FuseButtonWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: FuseButtonWidget | None
        subArgs = (x for x in args if not isinstance(x, FuseButtonWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, FuseButtonWidget):
                target = arg  # type: FuseButtonWidget
                break
        self.__m_target = target  # type: FuseButtonWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('label', target.setLabel, target.getLabel())
        self.addText('undoLabel', target.setUndoLabel, target.getUndoLabel())
        self.addText('doneLabel', target.setDoneLabel, target.getDoneLabel())
        self.addColor('color', target.setColor, target.getColor())
        self.addColor('background', target.setBackground, target.getBackground())
        self.addColor('fuseColor', target.setFuseColor, target.getFuseColor())
        self.addCombo('size', ['sm', 'md', 'lg'], target.setButtonSize, int(target.getButtonSize()))
        self.addSlider('radius', 0, 26, 1, target.setRadius, target.getRadius())
        self.addSlider('undoWindow', 1000, 10000, 500, target.setUndoWindow, target.getUndoWindow())
        self.addCombo('fuse', ['outline', 'bottom', 'top'], target.setFuse, int(target.getFuse()))
        self.addSlider('fuseThickness', 1.0, 4.0, 0.5, target.setFuseThickness, target.getFuseThickness())
        self.addSlider('crossfadeMs', 100, 300, 10, target.setCrossfadeMs, target.getCrossfadeMs())
        self.addCombo('commitOn', ['press', 'fuseEnd'], target.setCommitOn, int(target.getCommitOn()))
        self.addCheck('pauseOnHover', target.setPauseOnHover, target.isPauseOnHover())
        self.addCombo('settle', ['reset', 'stay'], target.setSettle, int(target.getSettle()))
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
        self.setWindowTitle(self.tr('FuseButton demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = FuseButtonWidget(
            label='Archive', undoLabel='Undo', doneLabel='Archived', icon='Archive02Icon', color='#f5f5f5',
            background='#27272a', fuseColor='#f5a524', size='md', radius=22, undoWindow=4000, fuse='outline',
            fuseThickness=1.5, crossfadeMs=200, commitOn='press', pauseOnHover=True, settle='reset', disabled=False)  # type: FuseButtonWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Press it, then undo before the fuse burns out (hover pauses it).'))  # type: QLabel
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
        self.widget.committed.connect(self.onCommitted)
        self.widget.undone.connect(self.onUndone)
        self.widget.fuseEnded.connect(self.onFuseEnded)
        self.widget.phaseChanged.connect(self.onPhaseChanged)
        self.preset = QComboBox()  # type: QComboBox
        self.preset.setProperty('role', 'demo')
        self.preset.addItems(['archive', 'send', 'delete'])
        self.preset.currentTextChanged.connect(self.onPreset)
        reset = QPushButton(self.tr('Reset'))  # type: QPushButton
        reset.setProperty('role', 'demo')
        reset.clicked.connect(self.widget.reset)
        bar = QHBoxLayout()  # type: QHBoxLayout
        bar.addStretch(1)
        bar.addWidget(self.preset)
        bar.addWidget(reset)
        bar.addStretch(1)
        self.stageLayout.insertLayout(self.stageLayout.count() - 2, bar)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot('QString')
    def onCommitted(self, v0):
        """
        :param v0: QString
        :return:
        """
        self.logEvent('committed({!r})'.format(v0))

    @pyqtSlot()
    def onUndone(self):
        """
        :return:
        """
        self.logEvent('undone()')

    @pyqtSlot()
    def onFuseEnded(self):
        """
        :return:
        """
        self.logEvent('fuseEnded()')

    @pyqtSlot('QString')
    def onPhaseChanged(self, v0):
        """
        :param v0: QString
        :return:
        """
        self.logEvent('phaseChanged({!r})'.format(v0))
    @pyqtSlot(str)
    def onPreset(self, name):
        """
        The original demo presets.
        :param name: str | unicode | QString
        :return:
        """
        label, done, icon, fuse = {'archive': ('Archive', 'Archived', 'Archive02Icon', '#f5a524'),
                                   'send': ('Send', 'Sent', 'SentIcon', '#5b8def'),
                                   'delete': ('Delete', 'Deleted', 'Delete02Icon', '#e5484d')}[name]
        self.widget.setLabel(label)
        self.widget.setDoneLabel(done)
        self.widget.setIcon(icon)
        self.widget.setFuseColor(fuse)
