# coding=utf-8
"""
Demo window for FocusLensWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QPushButton, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtCore import Qt
from ManyQt.QtWidgets import QFileDialog
from ManyQt.QtGui import QIcon
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .focuslens import FocusLensWidget
except ImportError:
    from focuslens import FocusLensWidget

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
    ControlPanel class: one row per FocusLensWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: FocusLensWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: FocusLensWidget | None
        subArgs = (x for x in args if not isinstance(x, FocusLensWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, FocusLensWidget):
                target = arg  # type: FocusLensWidget
                break
        self.__m_target = target  # type: FocusLensWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('alt', target.setAlt, target.getAlt())
        self.addSlider('zoom', 1.0, 6.0, 0.1, target.setZoom, target.getZoom())
        self.addSlider('diameter', 40, 300, 1, target.setDiameter, target.getDiameter())
        self.addSlider('refraction', 0.0, 1.0, 0.01, target.setRefraction, target.getRefraction())
        self.addSlider('dispersion', 0.0, 1.0, 0.01, target.setDispersion, target.getDispersion())
        self.addSlider('softness', 0.0, 1.0, 0.01, target.setSoftness, target.getSoftness())
        self.addSlider('width', 180, 660, 1, target.setPanelWidth, target.getPanelWidth())
        self.addText('aspectRatio', target.setAspectRatio, target.getAspectRatio())
        self.addSlider('radius', 0, 48, 1, target.setRadius, target.getRadius())
        self.addCheck('showBadge', target.setShowBadge, target.isShowBadge())
        self.addCheck('disabled', target.setDisabled, target.isDisabled())

        button = QPushButton(self.tr('Choose image…'))

        def chooseImage():
            result = QFileDialog.getOpenFileName(self, self.tr("Choose image"), "", "Images (*.jpg *.jpeg *.png *.bmp)")
            filename = result[0] if isinstance(result, tuple) else result
            if filename:
                target.setSrc(filename)

        button.clicked.connect(chooseImage)
        self.__m_grid.addWidget(button, self.__m_row, 0, 1, 2)
        self.__m_row += 1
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
        self.setWindowTitle(self.tr('FocusLens demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        self.widget = FocusLensWidget(src=join(dirname(__file__), 'logo.png'))
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr(u'Move to inspect. Click to pin, use arrows to adjust and Escape to unpin.'))  # type: QLabel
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
        self.widget.pinChanged.connect(lambda point: self.logEvent('Pinned at {}'.format(point) if point else 'Unpinned'))

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)
