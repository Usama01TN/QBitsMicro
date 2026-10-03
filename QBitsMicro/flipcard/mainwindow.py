# coding=utf-8
"""
Demo window for FlipCardWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtGui import QColor, QPainter, QPainterPath, QLinearGradient, QImage, QFont, QIcon
from ManyQt.QtCore import Qt, pyqtSlot, QRectF, QPointF
from os.path import dirname, join
from random import Random
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .flipcard import FlipCardWidget
except:
    from flipcard import FlipCardWidget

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
    ControlPanel class: one row per FlipCardWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: FlipCardWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: FlipCardWidget | None
        subArgs = (x for x in args if not isinstance(x, FlipCardWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, FlipCardWidget):
                target = arg  # type: FlipCardWidget
                break
        self.__m_target = target  # type: FlipCardWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addCheck('flipped', target.setFlipped, target.isFlipped())
        self.addCombo('axis', ['x', 'y'], target.setAxis, int(target.getAxis()))
        self.addCheck('flipOnClick', target.setFlipOnClick, target.isFlipOnClick())
        self.addCheck('draggable', target.setDraggable, target.isDraggable())
        self.addSlider('dragDistance', 0, 600, 10, target.setDragDistance, target.getDragDistance())
        self.addCheck('tilt', target.setTilt, target.isTilt())
        self.addSlider('tiltMax', 0, 30, 1, target.setTiltMax, target.getTiltMax())
        self.addCheck('glare', target.setGlare, target.isGlare())
        self.addSlider('glareOpacity', 0.0, 0.6, 0.02, target.setGlareOpacity, target.getGlareOpacity())
        self.addSlider('hoverScale', 1.0, 1.1, 0.01, target.setHoverScale, target.getHoverScale())
        self.addSlider('perspective', 400, 2400, 50, target.setPerspective, target.getPerspective())
        self.addSlider('stiffness', 60, 500, 10, target.setStiffness, target.getStiffness())
        self.addSlider('damping', 6, 50, 1, target.setDamping, target.getDamping())
        self.addSlider('width', 180, 380, 10, target.setCardWidth, target.getCardWidth())
        self.addSlider('height', 220, 460, 10, target.setCardHeight, target.getCardHeight())
        self.addSlider('radius', 0, 48, 1, target.setRadius, target.getRadius())
        self.addColor('background', target.setBackground, target.getBackground())
        self.addColor('color', target.setColor, target.getColor())
        self.addCheck('shadow', target.setShadow, target.isShadow())
        self.addColor('shadowColor', target.setShadowColor, target.getShadowColor())
        self.addSlider('shadowOpacity', 0.0, 1.0, 0.05, target.setShadowOpacity, target.getShadowOpacity())
        self.addCheck('disabled', target.setDisabled, target.isDisabled())
        self.addText('ariaLabel', target.setAriaLabel, target.getAriaLabel())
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
        self.setWindowTitle(self.tr('FlipCard demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 680)
        # Same props as the original usage example.
        self.widget = FlipCardWidget(
            axis='y', flipOnClick=True, draggable=True, dragDistance=0, tilt=True, tiltMax=12, glare=True,
            glareOpacity=0.22, hoverScale=1.03, perspective=1100, stiffness=170, damping=20, width=300, height=400,
            radius=22, background='#27272a', color='#f5f5f5', shadow=True, shadowColor='#000000', shadowOpacity=0.45,
            disabled=False)  # type: FlipCardWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Click to flip, or drag across the card and flick. Hover to tilt.'))  # type: QLabel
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
        self.widget.flipChanged.connect(self.onFlipChanged)
        self.landscape = self.makeLandscape(600, 800)  # type: QImage
        self.widget.setFront(self.landscape)
        self.widget.setBack(self.paintBack)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot(bool)
    def onFlipChanged(self, v0):
        """
        :param v0: bool
        :return:
        """
        self.logEvent('flipChanged({!r})'.format(v0))
    @staticmethod
    def makeLandscape(w, h):
        """
        A procedural wooded landscape (stand-in for the demo's painting).
        :param w: int
        :param h: int
        :return: QImage
        """
        img = QImage(w, h, QImage.Format_RGB32)  # type: QImage
        p = QPainter(img)  # type: QPainter
        p.setRenderHint(QPainter.Antialiasing, True)
        sky = QLinearGradient(0, 0, 0, h * 0.6)  # type: QLinearGradient
        sky.setColorAt(0.0, QColor('#8fa3a8'))
        sky.setColorAt(1.0, QColor('#e2d6b8'))
        p.fillRect(0, 0, w, h, sky)
        rnd = Random(7)  # type: Random
        for layer, (col, base) in enumerate((('#6f7a5a', 0.55), ('#4b5a3a', 0.65), ('#34402a', 0.78), ('#22291b', 0.9))):
            path = QPainterPath(QPointF(0, h))  # type: QPainterPath
            y = h * base  # type: float
            path.lineTo(0, y)
            for i in range(1, 9):
                path.quadTo(QPointF(w * (i - 0.5) / 8.0, y - rnd.uniform(10, 60)), QPointF(w * i / 8.0, y + rnd.uniform(-20, 20)))
            path.lineTo(w, h)
            p.fillPath(path, QColor(col))
            for _ in range(10 + layer * 6):
                x = rnd.uniform(0, w)  # type: float
                r = rnd.uniform(14, 34) * (1 + layer * 0.5)  # type: float
                ty = h * base - rnd.uniform(0, 40) + layer * 10  # type: float
                p.setBrush(QColor(col).darker(115 + layer * 10))
                p.setPen(Qt.NoPen)
                p.drawEllipse(QPointF(x, ty), r * 0.8, r * 1.3)
        p.end()
        return img

    def paintBack(self, p, rect):
        """
        Back face: faded mirrored image, gradient and the caption, like the original demo.
        :param p: QPainter
        :param rect: QRectF
        :return:
        """
        bg = self.widget.getBackground()  # type: QColor
        p.save()
        p.setOpacity(0.34)
        p.translate(rect.width(), 0)
        p.scale(-1, 1)
        p.drawImage(rect, self.landscape.convertToFormat(QImage.Format_Grayscale8))
        p.restore()
        g = QLinearGradient(0, 0, 0, rect.height())  # type: QLinearGradient
        for stop, a in ((0.0, 1.0), (0.26, 0.55), (0.46, 0.0), (0.58, 0.0), (0.8, 0.6), (1.0, 1.0)):
            c = QColor(bg)  # type: QColor
            c.setAlphaF(a)
            g.setColorAt(stop, c)
        p.fillRect(rect, g)
        f = QFont(self.font())  # type: QFont
        f.setPixelSize(27)
        f.setWeight(QFont.Weight(500))
        p.setFont(f)
        p.setPen(self.widget.getColor())
        p.drawText(QRectF(28, 26, rect.width() - 56, 40), Qt.AlignLeft | Qt.AlignTop, 'Wooded Landscape')
        f.setPixelSize(14)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setOpacity(0.7)
        p.drawText(QRectF(28, rect.height() - 50, rect.width() - 56, 24), Qt.AlignLeft | Qt.AlignBottom, '17th century')
        p.drawText(QRectF(28, rect.height() - 50, rect.width() - 56, 24), Qt.AlignRight | Qt.AlignBottom, 'Rijksmuseum')
