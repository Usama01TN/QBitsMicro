# coding=utf-8
"""
Demo window for FolderFloatWidget: the original usage example plus a control panel for every option.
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
    from .folderfloat import FolderFloatWidget
except:
    from folderfloat import FolderFloatWidget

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
    ControlPanel class: one row per FolderFloatWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: FolderFloatWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: FolderFloatWidget | None
        subArgs = (x for x in args if not isinstance(x, FolderFloatWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, FolderFloatWidget):
                target = arg  # type: FolderFloatWidget
                break
        self.__m_target = target  # type: FolderFloatWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('label', target.setLabel, target.getLabel())
        self.addText('sublabel', target.setSublabel, target.getSublabel())
        self.addCombo('trigger', ['hover', 'click'], target.setTrigger, int(target.getTrigger()))
        self.addCheck('closeOnSelect', target.setCloseOnSelect, target.isCloseOnSelect())
        self.addCheck('physics', target.setPhysics, target.isPhysics())
        self.addSlider('drift', 0.0, 1.0, 0.05, target.setDrift, target.getDrift())
        self.addColor('folderColor', target.setFolderColor, target.getFolderColor())
        self.addColor('frontColor', target.setFrontColor, target.getFrontColor())
        self.addColor('paperColor', target.setPaperColor, target.getPaperColor())
        self.addColor('itemColor', target.setItemColor, target.getItemColor())
        self.addColor('itemTextColor', target.setItemTextColor, target.getItemTextColor())
        self.addColor('labelColor', target.setLabelColor, target.getLabelColor())
        self.addSlider('width', 140, 320, 4, target.setFolderWidth, target.getFolderWidth())
        self.addSlider('height', 100, 240, 4, target.setFolderHeight, target.getFolderHeight())
        self.addSlider('radius', 0, 28, 1, target.setRadius, target.getRadius())
        self.addSlider('spread', 100, 280, 5, target.setSpread, target.getSpread())
        self.addSlider('lift', 0, 80, 2, target.setLift, target.getLift())
        self.addSlider('tilt', 0, 20, 1, target.setTilt, target.getTilt())
        self.addSlider('flapAngle', 0, 50, 1, target.setFlapAngle, target.getFlapAngle())
        self.addSlider('restAngle', 0, 30, 1, target.setRestAngle, target.getRestAngle())
        self.addSlider('openDuration', 200, 1000, 20, target.setOpenDuration, target.getOpenDuration())
        self.addSlider('stagger', 0, 120, 5, target.setStagger, target.getStagger())
        self.addSlider('bounce', 0.0, 0.6, 0.05, target.setBounce, target.getBounce())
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
        self.setWindowTitle(self.tr('FolderFloat demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(1000, 640)
        # Same props as the original usage example.
        self.widget = FolderFloatWidget(
            label='Design feedback', sublabel='', trigger='hover', closeOnSelect=True, physics=True, drift=0.5,
            folderColor='#3f3f46', frontColor='#52525b', paperColor='#f5f5f5', itemColor='#f5f5f5',
            itemTextColor='#18181b', labelColor='#f5f5f5', width=200, height=148, radius=14, spread=180, lift=26,
            tilt=8, flapAngle=34, restAngle=16, openDuration=520, stagger=45, bounce=0.3)  # type: FolderFloatWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Hover the folder. Drag the floating notes around, click one to pick it.'))  # type: QLabel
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
        self.widget.itemSelected.connect(self.onItemSelected)
        self.widget.openChanged.connect(self.onOpenChanged)


    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot('QString', int)
    def onItemSelected(self, v0, v1):
        """
        :param v0: QString
        :param v1: int
        :return:
        """
        self.logEvent('itemSelected({!r}, {!r})'.format(v0, v1))

    @pyqtSlot(bool)
    def onOpenChanged(self, v0):
        """
        :param v0: bool
        :return:
        """
        self.logEvent('openChanged({!r})'.format(v0))

