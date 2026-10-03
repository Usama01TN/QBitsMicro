# coding=utf-8
"""
Demo window for ShredderWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit
from ManyQt.QtGui import QColor, QImage, QPainter, QLinearGradient, QRadialGradient, QIcon
from ManyQt.QtCore import Qt, pyqtSlot, QPointF
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .shredder import ShredderWidget
except:
    from shredder import ShredderWidget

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
    ControlPanel class: one row per ShredderWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: ShredderWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: ShredderWidget | None
        subArgs = (x for x in args if not isinstance(x, ShredderWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, ShredderWidget):
                target = arg  # type: ShredderWidget
                break
        self.__m_target = target  # type: ShredderWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addSlider('rowHeight', 40, 96, 1, target.setRowHeight, target.getRowHeight())
        self.addSlider('width', 240, 480, 10, target.setShredderWidth, target.getShredderWidth())
        self.addSlider('height', 300, 640, 10, target.setShredderHeight, target.getShredderHeight())
        self.addSlider('inset', 0, 40, 1, target.setInset, target.getInset())
        self.addSlider('gap', 0, 24, 1, target.setGap, target.getGap())
        self.addSlider('slitHeight', 1, 12, 1, target.setSlitHeight, target.getSlitHeight())
        self.addSlider('fallHeight', 60, 260, 10, target.setFallHeight, target.getFallHeight())
        self.addSlider('feedSpeed', 60, 500, 10, target.setFeedSpeed, target.getFeedSpeed())
        self.addSlider('bite', 4, 40, 1, target.setBite, target.getBite())
        self.addCheck('autoFeed', target.setAutoFeed, target.isAutoFeed())
        self.addSlider('stripWidth', 4, 30, 1, target.setStripWidth, target.getStripWidth())
        self.addSlider('curl', 0.0, 3.0, 0.1, target.setCurl, target.getCurl())
        self.addCheck('autoAnimate', target.setAutoAnimate, target.isAutoAnimate())
        self.addCheck('loop', target.setLoop, target.isLoop())
        self.addCheck('loopAfterDelete', target.setLoopAfterDelete, target.isLoopAfterDelete())
        self.addSlider('dragTilt', 0, 20, 1, target.setDragTilt, target.getDragTilt())
        self.addSlider('lift', 1.0, 1.1, 0.01, target.setLift, target.getLift())
        self.addColor('slitColor', target.setSlitColor, target.getSlitColor())
        self.addColor('color', target.setColor, target.getColor())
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
        self.setWindowTitle(self.tr('Shredder demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 720)
        # Same props as the original usage example.
        self.widget = ShredderWidget(
            width=340, height=460, inset=14, gap=10, slitHeight=4, fallHeight=140, feedSpeed=180, bite=18, autoFeed=True,
            stripWidth=10, curl=1, autoAnimate=False, loop=False, loopAfterDelete=False, dragTilt=6, lift=1.02,
            slitColor='#3f3f46', color='#f5f5f5', disabled=False)  # type: ShredderWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.stageLayout.addWidget(self.widget, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Drag a row to reorder it, or push it into the slit. Tab + Delete shreds the focused row.'))  # type: QLabel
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

        self.run = 0  # type: int
        self.restart()
        self.widget.shredded.connect(self.onShredded)
        self.widget.reordered.connect(lambda items: self.logEvent('reordered: ' + ', '.join(i['title'] for i in items)))
        again = QPushButton(self.tr('Restart'))  # type: QPushButton
        again.setProperty('role', 'demo')
        again.clicked.connect(self.restart)
        self.stageLayout.insertWidget(self.stageLayout.count() - 2, again, 0, Qt.AlignCenter)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    FILES = [('Harbour at dusk', 'Edited yesterday', '4.1 MB', ('#1e3a8a', '#f59e0b')),
             ('Studio, take two', 'Edited 2 days ago', '2.8 MB', ('#e5e7eb', '#525252')),
             ('Fog over the bay', 'Edited last week', '6.3 MB', ('#94a3b8', '#0f172a')),
             ('Sunday market', 'Edited 12 Mar', '3.5 MB', ('#fde68a', '#7c2d12'))]  # type: list

    @staticmethod
    def makeThumb(top, bottom):
        """
        A small procedural "photo" (the original demo uses Unsplash images).
        :param top: str | unicode | QString
        :param bottom: str | unicode | QString
        :return: QImage
        """
        img = QImage(160, 160, QImage.Format_RGB32)  # type: QImage
        p = QPainter(img)  # type: QPainter
        p.setRenderHint(QPainter.Antialiasing, True)
        g = QLinearGradient(0, 0, 0, 160)  # type: QLinearGradient
        g.setColorAt(0.0, QColor(top))
        g.setColorAt(1.0, QColor(bottom))
        p.fillRect(0, 0, 160, 160, g)
        r = QRadialGradient(QPointF(110, 55), 40)  # type: QRadialGradient
        r.setColorAt(0.0, QColor(255, 255, 255, 200))
        r.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(0, 0, 160, 160, r)
        p.end()
        return img

    @pyqtSlot()
    def restart(self):
        """
        Like the original demo: fresh items with new ids (the widget is remounted there, reset here).
        :return:
        """
        self.run += 1
        self.widget.reset()
        self.widget.setItems([{'id': '{}-{}'.format(self.run, i), 'title': t, 'meta': m, 'size': s,
                               'image': self.makeThumb(*c)} for i, (t, m, s, c) in enumerate(self.FILES)])
        self.widget.reset()

    @pyqtSlot(object)
    def onShredded(self, item):
        """
        Remove the shredded row from the list unless a loop mode brings it back (as in the original demo).
        :param item: dict
        :return:
        """
        self.logEvent('shredded: {}'.format(item['title']))
        w = self.widget
        if not (w.isAutoAnimate() or w.isLoop() or w.isLoopAfterDelete()):
            w.setItems([i for i in w.getItems() if i['id'] != item['id']])
