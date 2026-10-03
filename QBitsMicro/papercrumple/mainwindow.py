# coding=utf-8
"""
Demo window for PaperCrumpleWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtGui import QColor, QImage, QPainter, QLinearGradient, QFont, QPainterPath, QIcon
from ManyQt.QtCore import Qt, pyqtSlot, QRectF, QPointF
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .papercrumple import PaperCrumpleWidget
except:
    from papercrumple import PaperCrumpleWidget

PANEL_QSS = '''
QWidget#panel { background: #111113; }
QLabel { color: #d4d4d8; font-size: 12px; }
QLabel[role="value"] { color: #71717a; }
QCheckBox { color: #d4d4d8; }
QLineEdit, QComboBox { background: #27272a; color: #f5f5f5; border: 0; border-radius: 6px; padding: 4px 8px; }
'''  # type: str

STAGE_QSS = '''
QWidget#stage { background: #e9e6df; }
QLabel#log { color: #71717a; font-size: 12px; }
QPushButton[role="demo"], QComboBox[role="demo"] { background: #27272a; color: #f5f5f5; border: 0;
    border-radius: 6px; padding: 5px 10px; }
QLabel[role="demo"] { color: #a1a1aa; }
'''  # type: str


class ControlPanel(QWidget):
    """
    ControlPanel class: one row per PaperCrumpleWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: PaperCrumpleWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: PaperCrumpleWidget | None
        subArgs = (x for x in args if not isinstance(x, PaperCrumpleWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, PaperCrumpleWidget):
                target = arg  # type: PaperCrumpleWidget
                break
        self.__m_target = target  # type: PaperCrumpleWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('alt', target.setAlt, target.getAlt())
        self.addSlider('width', 80, 440, 10, target.setPaperWidth, target.getPaperWidth())
        self.addSlider('height', 80, 440, 10, target.setPaperHeight, target.getPaperHeight())
        self.addCombo('imageFit', ['cover', 'contain'], target.setImageFit, int(target.getImageFit()))
        self.addCombo('releaseBehavior', ['restore', 'creased', 'stay'], target.setReleaseBehavior, int(target.getReleaseBehavior()))
        self.addSlider('crumpleAmount', 0.0, 1.0, 0.05, target.setCrumpleAmount, target.getCrumpleAmount())
        self.addSlider('crumpleDuration', 0.0, 2.0, 0.05, target.setCrumpleDuration, target.getCrumpleDuration())
        self.addSlider('releaseDuration', 0.0, 2.0, 0.05, target.setReleaseDuration, target.getReleaseDuration())
        self.addSlider('foldCount', 3, 16, 1, target.setFoldCount, target.getFoldCount())
        self.addSlider('foldSharpness', 0.0, 1.0, 0.05, target.setFoldSharpness, target.getFoldSharpness())
        self.addSlider('wrinkleDepth', 0.0, 2.0, 0.05, target.setWrinkleDepth, target.getWrinkleDepth())
        self.addSlider('creaseStrength', 0.0, 1.0, 0.05, target.setCreaseStrength, target.getCreaseStrength())
        self.addColor('paperColor', target.setPaperColor, target.getPaperColor())
        self.addSlider('roughness', 0.0, 1.0, 0.05, target.setRoughness, target.getRoughness())
        self.addSlider('paperTexture', 0.0, 1.0, 0.05, target.setPaperTexture, target.getPaperTexture())
        self.addSlider('lightIntensity', 0.0, 6.0, 0.1, target.setLightIntensity, target.getLightIntensity())
        self.addSlider('lightAngle', -180, 180, 5, target.setLightAngle, target.getLightAngle())
        self.addCheck('shadow', target.setShadow, target.isShadow())
        self.addSlider('shadowOpacity', 0.0, 0.7, 0.02, target.setShadowOpacity, target.getShadowOpacity())
        self.addCheck('draggable', target.setDraggable, target.isDraggable())
        self.addSlider('dragRotation', 0, 45, 1, target.setDragRotation, target.getDragRotation())
        self.addSlider('dragRadius', 0, 300, 10, target.setDragRadius, target.getDragRadius())
        self.addCheck('returnToOrigin', target.setReturnToOrigin, target.isReturnToOrigin())
        self.addSlider('rotation', -25, 25, 1, target.setRotation, target.getRotation())
        self.addSlider('seed', 1, 30, 1, target.setSeed, target.getSeed())
        self.addSlider('detail', 32, 96, 8, target.setDetail, target.getDetail())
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
        self.setWindowTitle(self.tr('PaperCrumple demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(1000, 620)
        # Same props as the original usage example.
        self.widget = PaperCrumpleWidget(
            width=400, height=400, sceneHeight=360, imageFit='contain', releaseBehavior='restore', crumpleAmount=0.85,
            crumpleDuration=0.55, releaseDuration=0.4, foldCount=6, foldSharpness=0.6, wrinkleDepth=0.65,
            creaseStrength=0.18, paperColor='#f4f0e8', roughness=0.92, paperTexture=0.08, lightIntensity=1.8,
            lightAngle=-35, shadow=True, shadowOpacity=0.16, draggable=True, dragRotation=10, dragRadius=180,
            returnToOrigin=True, rotation=0, seed=7, detail=64, disabled=False)  # type: PaperCrumpleWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Hold the picture to crumple it, drag it around, release to smooth it out.'))  # type: QLabel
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
        self.widget.stateChanged.connect(self.onStateChanged)
        self.widget.errorOccurred.connect(self.onErrorOccurred)
        self.widget.setSrc(self.makePoster(800, 800))
        self.log.setStyleSheet('color: #52525b;')
        self.releaseMode = QComboBox()  # type: QComboBox
        self.releaseMode.setProperty('role', 'demo')
        self.releaseMode.addItems(['restore', 'creased', 'stay'])
        self.releaseMode.currentTextChanged.connect(self.widget.setReleaseBehavior)
        reset = QPushButton(self.tr('Reset'))  # type: QPushButton
        reset.setProperty('role', 'demo')
        reset.clicked.connect(self.widget.reset)
        bar = QHBoxLayout()  # type: QHBoxLayout
        bar.addStretch(1)
        bar.addWidget(self.releaseMode)
        bar.addWidget(reset)
        bar.addStretch(1)
        self.stageLayout.addLayout(bar)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot('QString')
    def onStateChanged(self, v0):
        """
        :param v0: QString
        :return:
        """
        self.logEvent('stateChanged({!r})'.format(v0))

    @pyqtSlot('QString')
    def onErrorOccurred(self, v0):
        """
        :param v0: QString
        :return:
        """
        self.logEvent('errorOccurred({!r})'.format(v0))
    @staticmethod
    def makePoster(w, h):
        """
        A procedural poster to crumple.
        :param w: int
        :param h: int
        :return: QImage
        """
        img = QImage(w, h, QImage.Format_RGB32)  # type: QImage
        p = QPainter(img)  # type: QPainter
        p.setRenderHint(QPainter.Antialiasing, True)
        g = QLinearGradient(0, 0, w, h)  # type: QLinearGradient
        g.setColorAt(0.0, QColor('#ff7a59'))
        g.setColorAt(0.5, QColor('#ffb347'))
        g.setColorAt(1.0, QColor('#5227ff'))
        p.fillRect(0, 0, w, h, g)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 70))
        p.drawEllipse(QPointF(w * 0.68, h * 0.32), w * 0.22, w * 0.22)
        p.setBrush(QColor(24, 24, 27, 200))
        hill = QPainterPath(QPointF(0, h))  # type: QPainterPath
        hill.lineTo(0, h * 0.72)
        hill.quadTo(QPointF(w * 0.3, h * 0.52), QPointF(w * 0.55, h * 0.7))
        hill.quadTo(QPointF(w * 0.8, h * 0.86), QPointF(w, h * 0.66))
        hill.lineTo(w, h)
        p.drawPath(hill)
        f = QFont(p.font())  # type: QFont
        f.setPixelSize(int(h * 0.12))
        f.setWeight(QFont.Black)
        p.setFont(f)
        p.setPen(QColor('#ffffff'))
        p.drawText(QRectF(0, h * 0.78, w, h * 0.2), Qt.AlignCenter, 'PAPER')
        p.end()
        return img
