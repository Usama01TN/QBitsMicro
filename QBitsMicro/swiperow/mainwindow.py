# coding=utf-8
"""
Demo window for SwipeRowWidget: the original usage example plus a control panel for every option.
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
    from .swiperow import SwipeRowWidget
except:
    from swiperow import SwipeRowWidget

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
    ControlPanel class: one row per SwipeRowWidget option.
    """

    def __init__(self, *args, **kwargs):
        """
        :param target: SwipeRowWidget
        :param args: any
        :param kwargs: any
        """
        target = kwargs.pop('target', None)  # type: SwipeRowWidget | None
        subArgs = (x for x in args if not isinstance(x, SwipeRowWidget))
        super(ControlPanel, self).__init__(*subArgs, **kwargs)
        for arg in args:
            if isinstance(arg, SwipeRowWidget):
                target = arg  # type: SwipeRowWidget
                break
        self.__m_target = target  # type: SwipeRowWidget
        self.setObjectName('panel')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PANEL_QSS)
        self.__m_grid = QGridLayout(self)  # type: QGridLayout
        self.__m_grid.setContentsMargins(16, 16, 16, 16)
        self.__m_grid.setVerticalSpacing(6)
        self.__m_row = 0  # type: int
        self.addText('title', target.setTitle, target.getTitle())
        self.addText('subtitle', target.setSubtitle, target.getSubtitle())
        self.addColor('actionColor', target.setActionColor, target.getActionColor())
        self.addColor('drawerColor', target.setDrawerColor, target.getDrawerColor())
        self.addColor('rowColor', target.setRowColor, target.getRowColor())
        self.addColor('textColor', target.setTextColor, target.getTextColor())
        self.addSlider('height', 44, 96, 1, target.setRowHeight, target.getRowHeight())
        self.addSlider('radius', 0, 32, 1, target.setRadius, target.getRadius())
        self.addSlider('actionWidth', 56, 120, 2, target.setActionWidth, target.getActionWidth())
        self.addCombo('direction', ['left', 'right'], target.setDirection, int(target.getDirection()))
        self.addSlider('snapBounce', 0.0, 0.5, 0.02, target.setSnapBounce, target.getSnapBounce())
        self.addSlider('resistance', 0.1, 1.0, 0.05, target.setResistance, target.getResistance())
        self.addSlider('collapseMs', 0, 600, 10, target.setCollapseMs, target.getCollapseMs())
        self.addSlider('commitAt', 0.3, 0.95, 0.05, target.setCommitAt, target.getCommitAt())
        self.addCheck('fullSwipe', target.setFullSwipe, target.isFullSwipe())
        self.addCheck('disabled', target.setDisabled, target.isDisabled())
        self.addCheck('open', target.setOpened, target.isOpened())
        self.addCheck('closeOnAction', target.setCloseOnAction, target.isCloseOnAction())
        self.addText('label', target.setLabel, target.getLabel())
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
        self.setWindowTitle(self.tr('SwipeRow demo'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(960, 600)
        # Same props as the original usage example.
        self.widget = SwipeRowWidget(
            title='Quarterly report', subtitle='Ana Lima - 9:41',
            actions=[{'id': 'delete', 'label': 'Delete', 'icon': 'Delete02Icon'},
                     {'id': 'archive', 'label': 'Archive', 'icon': 'Archive02Icon', 'dismiss': True}],
            actionColor='#e5484d', drawerColor='#3f3f46', rowColor='#27272a', textColor='#f5f5f5', height=64, radius=16,
            actionWidth=80, direction='left', snapBounce=0.2, resistance=0.55, collapseMs=200, commitAt=0.6, fullSwipe=True,
            disabled=False)  # type: SwipeRowWidget
        stage = QWidget()  # type: QWidget
        stage.setObjectName('stage')
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setStyleSheet(STAGE_QSS)
        self.stageLayout = QVBoxLayout(stage)  # type: QVBoxLayout
        self.stageLayout.setContentsMargins(24, 24, 24, 24)
        self.stageLayout.addStretch(1)
        from ManyQt.QtWidgets import QWidget as _W, QVBoxLayout as _V
        self.rows = [self.widget]  # type: list
        self.listBox = _W()  # type: QWidget
        self.listBox.setFixedWidth(380)
        lay = _V(self.listBox)  # type: QVBoxLayout
        lay.setSpacing(10)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.widget)
        for title, sub in (('Design review', 'Sam Okafor - 9:12'), ('Invoice #2041', 'Billing - Yesterday'),
                           ('Weekend plans?', 'Mia - Mon')):
            row = SwipeRowWidget(title=title, subtitle=sub, actions=self.widget.getSwipeActions())  # type: SwipeRowWidget
            self.rows.append(row)
            lay.addWidget(row)
        self.stageLayout.addWidget(self.listBox, 0, Qt.AlignCenter)
        self.stageLayout.addStretch(1)
        self.log = QLabel(self.tr('Swipe a row left to reveal its actions; swipe all the way to delete it.'))  # type: QLabel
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
        self.widget.openChanged.connect(self.onOpenChanged)
        self.widget.actionTriggered.connect(self.onActionTriggered)
        for row in self.rows:
            row.committed.connect(lambda a, r=row: self.logEvent('committed({!r}) on {!r}'.format(a['id'], r.getTitle())))
            row.openChanged.connect(lambda on, r=row: self.closeOthers(r) if on else None)
        restore = QPushButton(self.tr('Restore rows'))  # type: QPushButton
        restore.setProperty('role', 'demo')
        restore.clicked.connect(lambda: [r.restore() for r in self.rows])
        self.stageLayout.insertWidget(self.stageLayout.count() - 2, restore, 0, Qt.AlignCenter)

    def logEvent(self, text):
        """
        :param text: str | unicode | QString
        :return:
        """
        self.log.setText(text)
        print(text)

    @pyqtSlot(bool)
    def onOpenChanged(self, v0):
        """
        :param v0: bool
        :return:
        """
        self.logEvent('openChanged({!r})'.format(v0))

    @pyqtSlot(object)
    def onActionTriggered(self, v0):
        """
        :param v0: object
        :return:
        """
        self.logEvent('actionTriggered({!r})'.format(v0))
    def closeOthers(self, keep):
        """
        Only one row open at a time, like the original demo.
        :param keep: SwipeRowWidget
        :return:
        """
        for r in self.rows:
            if r is not keep and r.isOpened():
                r.setOpened(False)
