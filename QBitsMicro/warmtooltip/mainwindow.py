# coding=utf-8
"""
Demo window for WarmTooltipWidget: the original usage example plus a control panel for every option.
"""
from ManyQt.QtWidgets import QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QSlider, QCheckBox, QComboBox, \
    QPushButton, QColorDialog, QScrollArea, QFrame, QGridLayout, QLineEdit, QToolButton, QBoxLayout
from ManyQt.QtCore import Qt, pyqtSlot, QSize
from ManyQt.QtGui import QColor, QIcon
from sys import path, platform
from os.path import dirname, join

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .warmtooltip import WarmTooltipWidget
except:
    from warmtooltip import WarmTooltipWidget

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
    ControlPanel class: one row per WarmTooltipWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: WarmTooltipWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: WarmTooltipWidget | None
        subArgs = (x for x in args if not isinstance(x, WarmTooltipWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, WarmTooltipWidget):
                target = arg  # type: WarmTooltipWidget
                break
        self.__m_target = target  # type: WarmTooltipWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addSlider('delay', 0, 1500, 50, target.setDelay, target.getDelay())
        self.addSlider('warmWindow', 0, 1500, 50, target.setWarmWindow, target.getWarmWindow())
        self.addSlider('travel', 0, 800, 10, target.setTravel, target.getTravel())
        self.addSlider('lean', 0, 20, 1, target.setLean, target.getLean())
        self.addCombo('side', ['top', 'bottom', 'left', 'right'], target.setSide, int(target.getSide()))
        self.addColor('surfaceColor', target.setSurfaceColor, target.getSurfaceColor())
        self.addColor('inkColor', target.setInkColor, target.getInkColor())
        self.addCombo('size', ['sm', 'md', 'lg'], target.setTipSize, int(target.getTipSize()))
        self.addSlider('radius', 0, 16, 1, target.setRadius, target.getRadius())
        self.addSlider('gap', 0, 24, 1, target.setGap, target.getGap())
        self.addCheck('arrow', target.setArrow, target.isArrow())
        self.addSlider('popDuration', 60, 500, 10, target.setPopDuration, target.getPopDuration())
        self.addSlider('popScale', 0.6, 1.0, 0.01, target.setPopScale, target.getPopScale())
        self.addSlider('popBlur', 0, 10, 1, target.setPopBlur, target.getPopBlur())
        self.addCheck('showFuse', target.setShowFuse, target.isShowFuse())
        self.addSlider('longPress', 200, 1200, 50, target.setLongPress, target.getLongPress())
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
        self.setWindowTitle(self.tr('WarmTooltip demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = WarmTooltipWidget(
            side='top', surfaceColor='#f5f5f5', inkColor='#18181b', size='md', radius=8, gap=8, arrow=True, delay=400,
            warmWindow=300, travel=320, popDuration=160, popScale=0.94, popBlur=4, lean=0, showFuse=False)  # type: WarmTooltipWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        self.toolbar = QWidget()  # type: QWidget
        self.toolbar.setObjectName('toolbar')
        self.toolbar.setAttribute(Qt.WA_StyledBackground, True)
        self.toolbar.setStyleSheet('QWidget#toolbar { background: #18181b; border-radius: 14px; }')
        self.barLayout = QBoxLayout(QBoxLayout.LeftToRight, self.toolbar)  # type: QBoxLayout
        self.barLayout.setContentsMargins(6, 6, 6, 6)
        self.barLayout.setSpacing(2)
        mod = u'\u2318' if platform == 'darwin' else 'Ctrl '
        self.buttons = []  # type: list
        for name, label, key, icon in (('Bold', 'Bold', mod + 'B', 'TextBoldIcon'),
                                       ('Italic', 'Italic', mod + 'I', 'TextItalicIcon'),
                                       ('Underline', 'Underline', mod + 'U', 'TextUnderlineIcon'),
                                       ('Link', 'Add link', mod + 'K', 'Link01Icon'),
                                       ('Insert image', 'Insert image', '', 'Image01Icon'),
                                       ('More', 'More options', '', 'MoreHorizontalIcon')):
            b = QToolButton()  # type: QToolButton
            b.setAccessibleName(name)
            b.setIcon(WarmTooltipWidget.toolIcon(icon, '#f5f5f5', 20, 1.8))
            b.setIconSize(QSize(20, 20))
            b.setFixedSize(44, 44)
            b.setFocusPolicy(Qt.TabFocus)
            b.setStyleSheet('QToolButton { background: transparent; border: 0; border-radius: 10px; }'
                            'QToolButton:hover { background: rgba(255, 255, 255, 0.08); }'
                            'QToolButton:focus { border: 2px solid #f5f5f5; }')
            self.barLayout.addWidget(b)
            self.widget.attach(b, label, key)
            self.buttons.append(b)
        self.stageLayout.addWidget(self.toolbar, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Hover a tool and wait; then sweep across the others - one label glides between them.'))  # type: QLabel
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
        self.leanBox = QCheckBox(self.tr('lean (10 deg)'))  # type: QCheckBox
        self.leanBox.setStyleSheet('color: #d4d4d8;')
        self.leanBox.toggled.connect(lambda on: self.widget.setLean(10 if on else 0))
        self.stageLayout.insertWidget(self.stageLayout.count() - 2, self.leanBox, 0, Qt.AlignCenter)
        self.widget.warmChanged.connect(self.onWarm)
        self.centralWidget().setFocusPolicy(Qt.ClickFocus)
        self.centralWidget().setFocus(Qt.OtherFocusReason)
        for combo in self.findChildren(QComboBox):
            if [combo.itemText(i) for i in range(combo.count())] == ['top', 'bottom', 'left', 'right']:
                combo.currentIndexChanged.connect(lambda i: self.orient())

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot(bool)
    def onWarm(self, warm):
        """
        Vertical toolbar for left / right tooltips, like the original demo.
        :param warm: bool
        :return:
        """
        self.logEvent('warmChanged({})'.format(warm))

    def orient(self):
        """
        Column toolbar for left / right tooltips.
        :return:
        """
        vertical = int(self.widget.getSide()) in (2, 3)  # type: bool
        self.barLayout.setDirection(QBoxLayout.TopToBottom if vertical else QBoxLayout.LeftToRight)

    def showEvent(self, event):
        """
        :param event: QShowEvent
        :return:
        """
        super(MainWindow, self).showEvent(event)
        self.orient()
