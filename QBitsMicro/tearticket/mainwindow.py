# coding=utf-8
"""
Demo window for TearTicketWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtGui import QColor, QFont, QImage, QPainter, QLinearGradient, QRadialGradient, QIcon
from ManyQt.QtCore import Qt, pyqtSlot, QRectF, QPointF
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .tearticket import TearTicketWidget
except:
    from tearticket import TearTicketWidget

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
    ControlPanel class: one row per TearTicketWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: TearTicketWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: TearTicketWidget | None
        subArgs = (x for x in args if not isinstance(x, TearTicketWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, TearTicketWidget):
                target = arg  # type: TearTicketWidget
                break
        self.__m_target = target  # type: TearTicketWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addCheck('scrim', target.setScrim, target.isScrim())
        self.addSlider('imageRadius', 0, 20, 1, target.setImageRadius, target.getImageRadius())
        self.addCombo('orientation', ['horizontal', 'vertical'], target.setOrientation, int(target.getOrientation()))
        self.addSlider('width', 320, 560, 10, target.setTicketWidth, target.getTicketWidth())
        self.addSlider('height', 160, 420, 10, target.setTicketHeight, target.getTicketHeight())
        self.addSlider('stubSize', 80, 220, 5, target.setStubSize, target.getStubSize())
        self.addSlider('radius', 0, 32, 1, target.setRadius, target.getRadius())
        self.addSlider('holes', 4, 24, 1, target.setHoles, target.getHoles())
        self.addSlider('holeSize', 2, 12, 0.5, target.setHoleSize, target.getHoleSize())
        self.addSlider('notch', 0, 12, 0.5, target.setNotch, target.getNotch())
        self.addSlider('roughness', 0, 3, 0.1, target.setRoughness, target.getRoughness())
        self.addSlider('tearAngle', 10, 60, 1, target.setTearAngle, target.getTearAngle())
        self.addSlider('stretch', 8, 60, 1, target.setStretch, target.getStretch())
        self.addSlider('resistance', 0.0, 0.95, 0.05, target.setResistance, target.getResistance())
        self.addSlider('rotate', -15, 15, 0.5, target.setRotate, target.getRotate())
        self.addCheck('tilt', target.setTilt, target.isTilt())
        self.addSlider('tiltMax', 0, 20, 1, target.setTiltMax, target.getTiltMax())
        self.addSlider('tiltReach', 0, 600, 10, target.setTiltReach, target.getTiltReach())
        self.addSlider('parallax', 0, 16, 1, target.setParallax, target.getParallax())
        self.addSlider('perspective', 400, 2400, 50, target.setPerspective, target.getPerspective())
        self.addColor('background', target.setBackground, target.getBackground())
        self.addColor('color', target.setColor, target.getColor())
        self.addCheck('border', target.setBorder, target.isBorder())
        self.addColor('borderColor', target.setBorderColor, target.getBorderColor())
        self.addSlider('borderWidth', 0.5, 3, 0.25, target.setBorderWidth, target.getBorderWidth())
        self.addColor('stubBackground', target.setStubBackground, target.getStubBackground())
        self.addCheck('recenter', target.setRecenter, target.isRecenter())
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
        self.setWindowTitle(self.tr('TearTicket demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(1080, 640)
        # Same props as the original usage example.
        self.widget = TearTicketWidget(
            orientation='horizontal', scrim=False, width=460, height=250, stubSize=150, radius=16, holes=12, holeSize=6,
            notch=3, roughness=0, tearAngle=30, stretch=30, resistance=0.45, rotate=4, tilt=True, tiltMax=9, tiltReach=260,
            parallax=6, perspective=1000, background='#27272a', color='#f5f5f5', border=True, borderWidth=1, recenter=True,
            disabled=False)  # type: TearTicketWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Grab the stub on the right and pull it off. Reset puts it back.'))  # type: QLabel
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
        self.widget.torn.connect(self.onTorn)
        self.widget.setImage(self.makeArt(600, 400))
        self.widget.setRenderContent(self.paintFace)
        self.widget.setRenderStub(self.paintStub)
        reset = QPushButton(self.tr('Reset'))  # type: QPushButton
        reset.setProperty('role', 'demo')
        reset.clicked.connect(self.widget.reset)
        self.stageLayout.insertWidget(self.stageLayout.count() - 2, reset, 0, Qt.AlignCenter)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot()
    def onTorn(self):
        """
        :return:
        """
        self.logEvent('torn()')
    @staticmethod
    def makeArt(w, h):
        """
        :param w: int
        :param h: int
        :return: QImage
        """
        img = QImage(w, h, QImage.Format_RGB32)  # type: QImage
        p = QPainter(img)  # type: QPainter
        g = QLinearGradient(0, 0, w, h)  # type: QLinearGradient
        g.setColorAt(0.0, QColor('#3b0764'))
        g.setColorAt(1.0, QColor('#0f172a'))
        p.fillRect(0, 0, w, h, g)
        r = QRadialGradient(QPointF(w * 0.7, h * 0.35), h * 0.5)  # type: QRadialGradient
        r.setColorAt(0.0, QColor(244, 114, 182, 220))
        r.setColorAt(1.0, QColor(244, 114, 182, 0))
        p.fillRect(0, 0, w, h, r)
        p.end()
        return img

    def _font(self, px, weight=QFont.Normal):
        """
        :param px: int
        :param weight: int
        :return: QFont
        """
        f = QFont(self.font())  # type: QFont
        f.setPixelSize(px)
        f.setWeight(weight)
        return f

    def paintFace(self, p, rect, torn):
        """
        :param p: QPainter
        :param rect: QRectF
        :param torn: bool
        :return:
        """
        p.setPen(QColor('#f5f5f5'))
        p.setFont(self._font(22, QFont.DemiBold))
        p.drawText(QRectF(rect.left() + 24, rect.bottom() - 82, rect.width() - 48, 30), Qt.AlignLeft | Qt.AlignVCenter,
                   'Midnight Matinee')
        p.setFont(self._font(13))
        p.setOpacity(p.opacity() * 0.6)
        p.drawText(QRectF(rect.left() + 24, rect.bottom() - 48, rect.width() - 48, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   'Fri 28 Nov  -  21:00  -  Rooftop gallery')

    def paintStub(self, p, rect, torn):
        """
        :param p: QPainter
        :param rect: QRectF
        :param torn: bool
        :return:
        """
        p.setPen(QColor('#f5f5f5'))
        p.setFont(self._font(17, QFont.Weight(500)))
        p.drawText(QRectF(rect.left() + 24, rect.top() + 30, rect.width() - 40, 24), Qt.AlignLeft | Qt.AlignVCenter,
                   'Admit one')
        p.setFont(self._font(12))
        p.setOpacity(p.opacity() * 0.5)
        p.drawText(QRectF(rect.left() + 24, rect.top() + 58, rect.width() - 40, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   'Row F - Seat 12')
        p.drawText(QRectF(rect.left() + 24, rect.bottom() - 46, rect.width() - 40, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   'No. 284619')
