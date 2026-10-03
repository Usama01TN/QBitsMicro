# -*- coding: utf-8 -*-
"""
GlideSelectWidget: a compact select, ported from React Bits "GlideSelect" (Micro).
- The trigger chip opens a small menu that pops from its corner (scale 0.95 -> 1, popDuration) and
  flips above / below to stay on screen; the chevron turns over.
- A highlight pill glides (glideDuration) to the hovered option; press and drag over the list to scrub,
  release to pick. The picked label fades in on the trigger.
- Keyboard: Enter / Space / arrows open, arrows / Home / End move, type-ahead, Enter picks, Escape closes.
The menu is a frameless, non-activating top-level window (it can overflow the parent); outside clicks
close it with the pop-out animation.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QPoint, QRect, pyqtSignal, pyqtSlot, pyqtProperty, \
    Q_ENUMS, QEasingCurve, QTimer, QElapsedTimer, QByteArray
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QFontMetricsF
from ManyQt.QtWidgets import QApplication, QWidget
from ManyQt.QtSvg import QSvgRenderer
from math import floor, sqrt, exp
from enum import IntEnum
from os import environ

SIZES = {0: (28, 26, 12), 1: (32, 30, 13), 2: (44, 40, 14)}  # type: dict
PAD = 4  # type: int
GAP = 1  # type: int
MENU_GAP = 6  # type: int
SHADOW = 16  # type: int
DEFAULT_OPTIONS = ['One', 'Two', 'Three']  # type: list

def clamp(x, a, b):
    """
    :param x: float | int
    :param a: float | int
    :param b: float | int
    :return: float | int
    """
    return a if x < a else b if x > b else x


def clamp01(v):
    """
    :param v: float | int
    :return: float | int
    """
    return 0.0 if v < 0.0 else 1.0 if v > 1.0 else float(v)


def lerp(a, b, t):
    """
    :param a: float | int
    :param b: float | int
    :param t: float | int
    :return: float | int
    """
    return a + (b - a) * t


def mixColor(a, b, p):
    """
    CSS color-mix(in srgb, a p, b).
    :param a: QColor
    :param b: QColor
    :param p: (float | int) weight of a, 0..1.
    :return: QColor
    """
    p = 0.0 if p < 0.0 else 1.0 if p > 1.0 else float(p)
    q = 1.0 - p
    return QColor(int(round(a.red() * p + b.red() * q)), int(round(a.green() * p + b.green() * q)),
                  int(round(a.blue() * p + b.blue() * q)), int(round(a.alpha() * p + b.alpha() * q)))


def withAlpha(c, alpha):
    """
    :param c: QColor
    :param alpha: (float | int) 0..1, multiplied with the color's own alpha.
    :return: QColor
    """
    r = QColor(c)  # type: QColor
    r.setAlphaF(max(0.0, min(1.0, c.alphaF() * float(alpha))))
    return r


def prefersReducedMotionEnv():
    """
    Equivalent of the prefers-reduced-motion media query: PREFER_REDUCED_MOTION=1 env var.
    :return: bool
    """
    return environ.get('PREFER_REDUCED_MOTION', '0').strip().lower() in ('1', 'true', 'yes', 'on')


def bezierEasing(x1, y1, x2, y2):
    """
    CSS cubic-bezier(x1, y1, x2, y2) as a QEasingCurve.
    :param x1: float | int
    :param y1: float | int
    :param x2: float | int
    :param y2: float | int
    :return: QEasingCurve
    """
    curve = QEasingCurve(QEasingCurve.BezierSpline)  # type: QEasingCurve
    curve.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1.0, 1.0))
    return curve


def findSpring(duration, bounce, mass=1.0):
    """
    Motion's findSpring(): stiffness / damping that settle a spring in duration seconds.
    :param duration: (float | int) s.
    :param bounce: (float | int) 0..1.
    :param mass: float | int
    :return: (tuple) (stiffness, damping, mass)
    """
    d = min(10.0, max(0.01, float(duration)))  # type: float
    zeta = min(1.0, max(0.05, 1.0 - float(bounce)))  # type: float
    safe = 0.001  # type: float

    def env(f):
        """
        :param f: float | int
        :return: float | int
        """
        if zeta < 1.0:
            e = f * zeta  # type: float
            b = f * sqrt(1.0 - zeta * zeta)  # type: float
            return safe - (e / b) * exp(-e * d)
        return -safe + exp(-f * d) * (f * d + 1.0)

    f = 5.0 / d  # type: float
    for _ in range(12):
        h = max(1e-6, f * 1e-4)  # type: float
        dv = (env(f + h) - env(f - h)) / (2.0 * h)  # type: float
        if dv == 0:
            break
        f = max(0.01, f - env(f) / dv)
    stiffness = f * f * mass  # type: float
    return stiffness, zeta * 2.0 * sqrt(mass * stiffness), mass


def sampleKeyframes(keys, times, t, easing=None):
    """
    :param keys: list[float]
    :param times: (list[float]) offsets 0..1, same length as keys.
    :param t: (float | int) progress 0..1.
    :param easing: (QEasingCurve | None) per-segment easing.
    :return: float | int
    """
    if len(keys) == 1 or t <= times[0]:
        return keys[0]
    for i in range(1, len(keys)):
        if t <= times[i] or i == len(keys) - 1:
            span = times[i] - times[i - 1]  # type: float
            lt = 1.0 if span <= 0 else min(1.0, max(0.0, (t - times[i - 1]) / span))  # type: float
            e = easing.valueForProgress(lt) if easing is not None else lt  # type: float
            return keys[i - 1] + (keys[i] - keys[i - 1]) * e
    return keys[-1]


class MotionValue(object):
    """
    Minimal Motion motionValue: a value animated by springs (duration + bounce, or stiffness /
    damping / mass) or tweens (duration + easing), with optional delay. Driven by step(now, dt).
    """

    def __init__(self, value=0.0):
        """
        :param value: float | int
        """
        self.value = float(value)  # type: float
        self.velocity = 0.0  # type: float
        self.target = float(value)  # type: float
        self.mode = None  # type: str | None
        self.start = 0.0  # type: float
        self.origin = float(value)  # type: float
        self.duration = 0.3  # type: float
        self.k = 100.0  # type: float
        self.c = 10.0  # type: float
        self.m = 1.0  # type: float
        self.restDelta = 0.005  # type: float
        self.restSpeed = 0.01  # type: float
        self.easing = None  # type: QEasingCurve | None
        self.onDone = None  # type: callable | None
        self.keys = None  # type: list | None
        self.times = None  # type: list | None

    def get(self):
        """
        :return: float | int
        """
        return self.value

    def isAnimating(self):
        """
        :return: bool
        """
        return self.mode is not None

    def jump(self, v):
        """
        Set the value immediately and stop any animation.
        :param v: float | int
        :return:
        """
        self.value = float(v)  # type: float
        self.target = float(v)  # type: float
        self.velocity = 0.0  # type: float
        self.mode = None  # type: str | None
        self.onDone = None  # type: callable | None

    def stop(self):
        """
        :return:
        """
        self.mode = None  # type: str | None
        self.onDone = None  # type: callable | None

    def _rest(self, to):
        """
        :param to: float | int
        :return:
        """
        granular = abs(to - self.value) < 5.0  # type: bool
        self.restDelta = 0.005 if granular else 0.5  # type: float
        self.restSpeed = 0.01 if granular else 2.0  # type: float

    def springTo(self, to, now, duration=0.3, bounce=0.25, delay=0.0, velocity=None, onDone=None):
        """
        Spring defined by duration (s) and bounce (0..1), like animate(mv, to, {type: 'spring'}).
        :param to: float | int
        :param now: (float | int) clock, s.
        :param duration: float | int
        :param bounce: float | int
        :param delay: (float | int) s.
        :param velocity: (float | None) initial velocity, units/s.
        :param onDone: callable | None
        :return:
        """
        k, c, m = findSpring(duration, bounce)
        self.physicsTo(to, now, k, c, m, delay, velocity, onDone)

    def physicsTo(self, to, now, stiffness=100.0, damping=10.0, mass=1.0, delay=0.0, velocity=None, onDone=None):
        """
        Spring defined by stiffness / damping / mass (Motion defaults 100 / 10 / 1).
        :param to: float | int
        :param now: (float | int) clock, s.
        :param stiffness: float | int
        :param damping: float | int
        :param mass: float | int
        :param delay: (float | int) s.
        :param velocity: (float | None) units/s.
        :param onDone: callable | None
        :return:
        """
        self.mode = 'spring'  # type: str
        self.target = float(to)  # type: float
        self.start = now + max(0.0, float(delay))  # type: float
        self.k = max(0.01, float(stiffness))  # type: float
        self.c = max(0.0, float(damping))  # type: float
        self.m = max(0.01, float(mass))  # type: float
        if velocity is not None:
            self.velocity = float(velocity)  # type: float
        self.onDone = onDone  # type: callable | None
        self._rest(self.target)

    def tweenTo(self, to, now, duration=0.3, easing=None, delay=0.0, onDone=None):
        """
        :param to: float | int
        :param now: (float | int) clock, s.
        :param duration: (float | int) s.
        :param easing: QEasingCurve | None
        :param delay: (float | int) s.
        :param onDone: callable | None
        :return:
        """
        self.mode = 'tweenWait'  # type: str
        self.target = float(to)  # type: float
        self.start = now + max(0.0, float(delay))  # type: float
        self.duration = max(0.0, float(duration))  # type: float
        self.easing = easing  # type: QEasingCurve | None
        self.onDone = onDone  # type: callable | None
        self.keys = None  # type: list | None

    def keyframesTo(self, keys, now, duration=0.3, easing=None, delay=0.0, onDone=None, times=None):
        """
        Keyframes over duration (Motion animate(mv, [a, b, c]) / element.animate()); each segment
        uses easing. times are offsets 0..1 (evenly spaced when None).
        :param keys: list[float]
        :param now: (float | int) clock, s.
        :param duration: (float | int) s.
        :param easing: QEasingCurve | None
        :param delay: (float | int) s.
        :param onDone: callable | None
        :param times: list[float] | None
        :return:
        """
        self.tweenTo(keys[-1], now, duration, easing, delay, onDone)
        self.keys = [float(k) for k in keys]  # type: list
        n = len(self.keys) - 1  # type: int
        self.times = list(times) if times else [i / float(max(1, n)) for i in range(n + 1)]  # type: list

    def step(self, now, dt):
        """
        :param now: (float | int) clock, s.
        :param dt: (float | int) seconds since the last step.
        :return: (bool) True while animating.
        """
        if self.mode is None:
            return False
        if now < self.start:
            return True
        if self.mode == 'tweenWait':
            self.origin = self.value  # type: float
            self.mode = 'tween'  # type: str
        if self.mode == 'tween':
            t = 1.0 if self.duration <= 0 else min(1.0, (now - self.start) / self.duration)  # type: float
            if self.keys:
                self.value = sampleKeyframes(self.keys, self.times, t, self.easing)  # type: float
            else:
                e = self.easing.valueForProgress(t) if self.easing is not None else t  # type: float
                self.value = self.origin + (self.target - self.origin) * e  # type: float
            if t >= 1.0:
                self._finish()
                return False
            return True
        sub = 8  # type: int
        h = min(0.05, max(0.0, dt)) / sub  # type: float
        k, c, m, x0 = self.k, self.c, self.m, self.target
        for _ in range(sub):
            a = (-k * (self.value - x0) - c * self.velocity) / m  # type: float
            self.velocity += a * h
            self.value += self.velocity * h
        if abs(self.value - x0) <= self.restDelta and abs(self.velocity) <= self.restSpeed:
            self._finish()
            return False
        return True

    def _finish(self):
        """
        :return:
        """
        self.value = self.target  # type: float
        self.velocity = 0.0  # type: float
        self.mode = None  # type: str | None
        cb = self.onDone  # type: callable | None
        self.onDone = None  # type: callable | None
        if callable(cb):
            cb()


class MotionClock(object):
    """
    Frame loop shared by a widget's motion values: a parented 16 ms QTimer that steps every
    registered MotionValue, calls an optional onFrame(now, dt) -> bool (True keeps it running),
    repaints the widget and stops itself when everything is idle.
    """

    def __init__(self, widget, onFrame=None):
        """
        :param widget: QWidget
        :param onFrame: callable | None
        """
        self.widget = widget  # type: QWidget
        self.values = []  # type: list
        self.onFrame = onFrame  # type: callable | None
        self.clock = QElapsedTimer()  # type: QElapsedTimer
        self.clock.start()
        self.last = 0.0  # type: float
        self.timer = QTimer(widget)  # type: QTimer
        self.timer.timeout.connect(self.tick)

    def now(self):
        """
        :return: (float | int) seconds since creation.
        """
        return self.clock.elapsed() / 1000.0

    def add(self, *values):
        """
        :param values: MotionValue
        :return: (MotionValue) the first value, for chaining.
        """
        self.values.extend(values)
        return values[0] if values else None

    def remove(self, *values):
        """
        :param values: MotionValue
        :return:
        """
        for v in values:
            if v in self.values:
                self.values.remove(v)

    def kick(self):
        """
        Make sure the loop runs (call after starting any animation).
        :return:
        """
        if not self.timer.isActive():
            self.last = self.now()  # type: float
            self.timer.start(16)
        self.widget.update()

    def stop(self):
        """
        :return:
        """
        self.timer.stop()

    def tick(self):
        """
        :return:
        """
        now = self.now()  # type: float
        dt = now - self.last  # type: float
        self.last = now  # type: float
        busy = False  # type: bool
        for v in list(self.values):
            if v.step(now, dt):
                busy = True
        if callable(self.onFrame) and self.onFrame(now, dt):
            busy = True
        if not busy:
            self.timer.stop()
        self.widget.update()


def pxFont(widget, px, weight=50, letterSpacingEm=0.0, family=None):
    """
    QFont sized in CSS pixels.
    :param widget: QWidget
    :param px: (float | int) CSS font-size.
    :param weight: (int) QFont weight (Normal 50, Medium 57, DemiBold 63, Bold 75).
    :param letterSpacingEm: (float | int) CSS letter-spacing in em.
    :param family: str | None
    :return: QFont
    """
    f = QFont(widget.font())  # type: QFont
    if family:
        f.setFamily(family)
    dpi = widget.logicalDpiY() if widget is not None else 96  # type: int
    f.setPointSizeF(max(1.0, px * 72.0 / max(1, dpi)))
    f.setWeight(weight)
    f.setStyleStrategy(QFont.PreferAntialias)
    if letterSpacingEm:
        f.setLetterSpacing(QFont.AbsoluteSpacing, letterSpacingEm * px)
    return f


def textWidth(font, text):
    """
    :param font: QFont
    :param text: str | unicode | QString
    :return: float | int
    """
    m = QFontMetricsF(font)  # type: QFontMetricsF
    return m.horizontalAdvance(text) if hasattr(m, 'horizontalAdvance') else m.width(text)


def drawIcon(painter, rect, name, color, strokeWidth=None, fill=False):
    """
    Draw a Hugeicons icon (24x24 viewBox) into rect, recoloured (currentColor -> color).
    :param painter: QPainter
    :param rect: QRectF
    :param name: (str | unicode | QString) key of ICONS.
    :param color: QColor
    :param strokeWidth: (float | None) overrides the icon stroke width (viewBox units).
    :param fill: (bool) fill paths with the color too (HugeiconsIcon fill="currentColor").
    :return:
    """
    els = ICONS.get(name)  # type: list | None
    if not els:
        return
    key = (name, color.rgba(), strokeWidth, fill)  # type: tuple
    renderer = _ICON_CACHE.get(key)  # type: QSvgRenderer | None
    if renderer is None:
        hexc = color.name()  # type: str
        parts = []  # type: list[str]
        for tag, attrs in els:
            a = []  # type: list[str]
            for k, v in attrs.items():
                k2 = {'strokeLinecap': 'stroke-linecap', 'strokeLinejoin': 'stroke-linejoin',
                      'strokeWidth': 'stroke-width', 'fillRule': 'fill-rule', 'clipRule': 'clip-rule'}.get(k, k)
                if k == 'strokeWidth' and strokeWidth is not None:
                    v = '{}'.format(strokeWidth)
                if v == 'currentColor':
                    v = hexc
                a.append('{}="{}"'.format(k2, v))
            if tag == 'path' and 'fill' not in attrs:
                a.append('fill="{}"'.format(hexc if fill else 'none'))
            parts.append('<{} {}/>'.format(tag, ' '.join(a)))
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               'stroke-opacity="{0}" fill-opacity="{0}">{1}</svg>').format(color.alphaF(), ''.join(parts))
        renderer = QSvgRenderer(QByteArray(svg.encode('utf-8')))  # type: QSvgRenderer
        if len(_ICON_CACHE) > 256:
            _ICON_CACHE.clear()
        _ICON_CACHE[key] = renderer
    renderer.render(painter, QRectF(rect))


ICONS = {
    "ArrowDown01Icon": [["path", {"d": "M18 9.00005C18 9.00005 13.5811 15 12 15C10.4188 15 6 9 6 9",
                                  "stroke": "currentColor", "strokeLinecap": "round", "strokeLinejoin": "round",
                                  "strokeWidth": "1.5"}]],
    "Tick02Icon": [["path", {"d": "M5 14L8.5 17.5L19 6.5", "stroke": "currentColor", "strokeLinecap": "round",
                             "strokeLinejoin": "round", "strokeWidth": "1.5"}]]}  # type: dict
_ICON_CACHE = {}  # type: dict


def normItem(o):
    """
    :param o: str | dict
    :return: dict
    """
    if isinstance(o, dict):
        d = dict(o)  # type: dict
        d.setdefault('label', d.get('value', ''))
        d['value'] = u'{}'.format(d.get('value', d['label']))
        return d
    return {'value': u'{}'.format(o), 'label': u'{}'.format(o)}


class GlideMenu(QWidget):
    """
    GlideMenu class: the floating list window of a GlideSelectWidget (painted and driven by it).
    """

    def __init__(self, *args, **kwargs):
        """
        :param owner: GlideSelectWidget
        :param args: any
        :param kwargs: any
        """
        owner = kwargs.pop('owner', None)  # type: QWidget | None
        super(GlideMenu, self).__init__(*args, **kwargs)
        self.__m_owner = owner  # type: QWidget | None
        self.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        self.__m_owner._paintMenu(p, QRectF(self.rect()))
        p.end()

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self.__m_owner._menuMouse('down', e.localPos())

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self.__m_owner._menuMouse('move', e.localPos())

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self.__m_owner._menuMouse('up', e.localPos())

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_owner._menuMouse('leave', QPointF())
        super(GlideMenu, self).leaveEvent(e)


class GlideSelectWidget(QWidget):
    """
    GlideSelectWidget class.
    """

    class Size(IntEnum):
        """
        Size enumeration class.
        """
        Sm = 0  # type: int
        Md = 1  # type: int
        Lg = 2  # type: int

    Sm = Size.Sm  # type: int
    Md = Size.Md  # type: int
    Lg = Size.Lg  # type: int

    class Placement(IntEnum):
        """
        Placement enumeration class.
        """
        Bottom = 0  # type: int
        Top = 1  # type: int

    Bottom = Placement.Bottom  # type: int
    Top = Placement.Top  # type: int

    class Align(IntEnum):
        """
        Align enumeration class.
        """
        Left = 0  # type: int
        Right = 1  # type: int

    Left = Align.Left  # type: int
    Right = Align.Right  # type: int

    currentChanged = pyqtSignal('QString', object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param options: (list) str or {value, label, tag} items.
        :param value: (str | unicode | QString) selected value (defaultValue alias).
        :param placeholder: str | unicode | QString
        :param showTags: bool
        :param accentColor: QColor | Qt.GlobalColor | int | str | QString
        :param surfaceColor: QColor | Qt.GlobalColor | int | str | QString
        :param highlightColor: QColor | Qt.GlobalColor | int | str | QString
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :param size: Size | int | str
        :param radius: int
        :param menuWidth: int
        :param placement: Placement | int | str
        :param align: Align | int | str
        :param popDuration: (int) ms.
        :param glideDuration: (int) ms.
        :param rememberPosition: bool
        :param disabled: bool
        :param ariaLabel: str | unicode | QString
        :param currentChanged: callable | None (alias: onChange)
        :param args: any
        :param kwargs: any
        """
        options = kwargs.pop('options', DEFAULT_OPTIONS)  # type: list
        value = kwargs.pop('value', kwargs.pop('defaultValue', ''))  # type: str
        placeholder = kwargs.pop('placeholder', 'Select...')  # type: str
        showTags = kwargs.pop('showTags', True)  # type: bool
        accentColor = kwargs.pop('accentColor', '#f5f5f5')  # type: QColor
        surfaceColor = kwargs.pop('surfaceColor', '#27272a')  # type: QColor
        highlightColor = kwargs.pop('highlightColor', '#3f3f46')  # type: QColor
        textColor = kwargs.pop('textColor', '#f5f5f5')  # type: QColor
        size = kwargs.pop('size', 'md')  # type: GlideSelectWidget.Size
        radius = kwargs.pop('radius', 10)  # type: int
        menuWidth = kwargs.pop('menuWidth', 176)  # type: int
        placement = kwargs.pop('placement', 'bottom')  # type: GlideSelectWidget.Placement
        align = kwargs.pop('align', 'left')  # type: GlideSelectWidget.Align
        popDuration = kwargs.pop('popDuration', 180)  # type: int
        glideDuration = kwargs.pop('glideDuration', 220)  # type: int
        rememberPosition = kwargs.pop('rememberPosition', True)  # type: bool
        disabled = kwargs.pop('disabled', False)  # type: bool
        ariaLabel = kwargs.pop('ariaLabel', 'Select')  # type: str
        currentChanged = kwargs.pop('currentChanged', kwargs.pop('onChange', None))  # type: callable | None
        super(GlideSelectWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_options = [normItem(o) for o in (options or [])]  # type: list
        self.__m_value = '' if value is None else u'{}'.format(value)  # type: str
        self.__m_placeholder = '' if placeholder is None else u'{}'.format(placeholder)  # type: str
        self.__m_showTags = bool(showTags)  # type: bool
        self.__m_accentColor = accentColor if isinstance(accentColor, QColor) else QColor(accentColor)  # type: QColor
        self.__m_surfaceColor = surfaceColor if isinstance(surfaceColor, QColor) else QColor(surfaceColor)  # type: QColor
        self.__m_highlightColor = highlightColor if isinstance(highlightColor, QColor) else QColor(highlightColor)  # type: QColor
        self.__m_textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        self.__m_size = self._toSize(size)  # type: Size
        self.__m_radius = max(0, int(radius))  # type: int
        self.__m_menuWidth = max(40, int(menuWidth))  # type: int
        self.__m_placement = self._toPlacement(placement)  # type: GlideSelectWidget.Placement
        self.__m_align = self._toAlign(align)  # type: Align
        self.__m_popDuration = max(0, int(popDuration))  # type: int
        self.__m_glideDuration = max(0, int(glideDuration))  # type: int
        self.__m_rememberPosition = bool(rememberPosition)  # type: bool
        self.__m_ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if callable(currentChanged):
            self.currentChanged.connect(currentChanged)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_easeOut = bezierEasing(0.23, 1.0, 0.32, 1.0)  # type: QEasingCurve
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_motion = MotionClock(self, self._frame)  # type: MotionClock
        self.__m_phase = 'closed'  # type: str
        self.__m_active = None  # type: int | None
        self.__m_side = int(self.__m_placement)  # type: int
        self.__m_pop = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_pillY = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_pillO = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_chev = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_hoverMv = self.__m_motion.add(MotionValue(0.0))  # type: MotionValue
        self.__m_press = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_swap = self.__m_motion.add(MotionValue(1.0))  # type: MotionValue
        self.__m_scrub = False  # type: bool
        self.__m_menu = GlideMenu(self, owner=self)  # type: GlideMenu
        self.__m_menuRect = QRectF()  # type: QRectF
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_ariaLabel)
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toSize(value):
        """
        :param value: Size | int | str
        :return: GlideSelectWidget.Size
        """
        if hasattr(value, 'encode'):
            return {'sm': GlideSelectWidget.Size.Sm, 'md': GlideSelectWidget.Size.Md,
                    'lg': GlideSelectWidget.Size.Lg}.get(value.strip().lower(), GlideSelectWidget.Size.Sm)
        return GlideSelectWidget.Size(int(value))

    @staticmethod
    def _toPlacement(value):
        """
        :param value: Placement | int | str
        :return: GlideSelectWidget.Placement
        """
        if hasattr(value, 'encode'):
            return {'bottom': GlideSelectWidget.Placement.Bottom, 'top': GlideSelectWidget.Placement.Top}.get(
                value.strip().lower(), GlideSelectWidget.Placement.Bottom)
        return GlideSelectWidget.Placement(int(value))

    @staticmethod
    def _toAlign(value):
        """
        :param value: Align | int | str
        :return: GlideSelectWidget.Align
        """
        if hasattr(value, 'encode'):
            return {'left': GlideSelectWidget.Align.Left, 'right': GlideSelectWidget.Align.Right}.get(value.strip().lower(), GlideSelectWidget.Align.Left)
        return GlideSelectWidget.Align(int(value))

    # ---------- Helpers ----------
    def _S(self):
        """
        :return: (tuple) chip, row, font.
        """
        return SIZES[int(self.__m_size)]

    def _step(self):
        """
        :return: int
        """
        return self._S()[1] + GAP

    def _inner(self):
        """
        :return: float | int
        """
        return float(max(3, self.__m_radius - 4))

    def _selected(self):
        """
        :return: int
        """
        for i, it in enumerate(self.__m_options):
            if it['value'] == self.__m_value:
                return i
        return -1

    def _font(self, delta=0, weight=QFont.Weight(500)):
        """
        :param delta: (int) px added to the size font.
        :param weight: int
        :return: QFont
        """
        return pxFont(self, self._S()[2] + delta, weight)

    def _labelText(self):
        """
        :return: str | unicode | QString
        """
        s = self._selected()  # type: int
        return self.__m_options[s]['label'] if s >= 0 else self.__m_placeholder

    def _chipRect(self):
        """
        :return: QRectF
        """
        chip = float(self._S()[0])  # type: float
        w = 10 + textWidth(self._font(), self._labelText()) + 6 + 12 + 8  # type: float
        return QRectF(0.5, (self.height() - chip) / 2.0, w, chip)

    def _relayout(self):
        """
        :return:
        """
        self.updateGeometry()
        self.update()
        if self.__m_phase != 'closed':
            self._placeMenu()

    def _popOut(self):
        """
        :return: float | int
        """
        return round(self.__m_popDuration * 2.0 / 3.0) / 1000.0

    def _menuSize(self):
        """
        :return: QSize (menu body, without the shadow margin).
        """
        n = len(self.__m_options)  # type: int
        h = PAD * 2 + n * self._S()[1] + max(0, n - 1) * GAP  # type: int
        return QSize(max(self.__m_menuWidth, int(self._chipRect().width())), h)

    def _placeMenu(self):
        """
        Position the menu window (flip side if it would leave the screen).
        :return:
        """
        ms = self._menuSize()  # type: QSize
        chip = self._chipRect()  # type: QRectF
        top = self.mapToGlobal(QPoint(int(chip.left()), int(chip.top())))  # type: QPoint
        bottom = self.mapToGlobal(QPoint(int(chip.left()), int(chip.bottom())))  # type: QPoint
        screen = QApplication.desktop().availableGeometry(self) if hasattr(QApplication, 'desktop') else QRect()
        need = ms.height() + MENU_GAP  # type: int
        side = int(self.__m_placement)  # type: int
        if side == 0 and bottom.y() + need > screen.bottom():
            side = 1
        elif side == 1 and top.y() - need < screen.top():
            side = 0
        self.__m_side = side  # type: int
        x = top.x() if self.__m_align == GlideSelectWidget.Left else top.x() + int(chip.width()) - ms.width()  # type: int
        y = bottom.y() + MENU_GAP if side == 0 else top.y() - MENU_GAP - ms.height()  # type: int
        self.__m_menu.setGeometry(x - SHADOW, y - SHADOW, ms.width() + 2 * SHADOW, ms.height() + 2 * SHADOW)
        self.__m_menuRect = QRectF(SHADOW, SHADOW, ms.width(), ms.height())  # type: QRectF

    def _setActive(self, i, instant=False):
        """
        :param i: int | None
        :param instant: (bool) jump instead of gliding.
        :return:
        """
        now = self.__m_motion.now()  # type: float
        if i is None:
            self.__m_active = None  # type: int | None
            self.__m_pillO.tweenTo(0.0, now, 0.15, self.__m_ease)
        else:
            y = float(i * self._step())  # type: float
            jump = instant or self.__m_pillO.target < 1.0 or self.__m_reduce  # type: bool
            if jump:
                self.__m_pillY.jump(y)
            else:
                self.__m_pillY.tweenTo(y, now, self.__m_glideDuration / 1000.0, self.__m_easeOut)
            self.__m_pillO.tweenTo(1.0, now, 0.15, self.__m_ease)
            self.__m_active = i  # type: int | None
        self.__m_motion.kick()

    def _open(self, viaKey):
        """
        :param viaKey: bool
        :return:
        """
        if not self.isEnabled() or not self.__m_options:
            return
        s = self._selected()  # type: int
        self.__m_phase = 'open'  # type: str
        self._placeMenu()
        self.__m_pillY.jump(max(0, s) * self._step())
        self.__m_pillO.jump(0.0)
        self.__m_active = None  # type: int | None
        if s >= 0 or viaKey:
            self._setActive(s if s >= 0 else 0, True)
        self.__m_pop.jump(0.0)
        self.__m_pop.tweenTo(1.0, self.__m_motion.now(), 0.0 if viaKey else self.__m_popDuration / 1000.0,
                             self.__m_easeOut)
        self.__m_chev.tweenTo(1.0, self.__m_motion.now(), 0.0 if self.__m_reduce else 0.2, self.__m_easeOut)
        self.__m_menu.show()
        QApplication.instance().installEventFilter(self)
        self.__m_motion.kick()

    def _close(self, mode):
        """
        :param mode: (str | unicode | QString) 'instant' | 'pop'.
        :return:
        """
        if self.__m_phase == 'closed':
            return
        self.__m_active = None  # type: int | None
        self.__m_scrub = False  # type: bool
        now = self.__m_motion.now()  # type: float
        self.__m_chev.tweenTo(0.0, now, 0.0 if self.__m_reduce else 0.2, self.__m_easeOut)
        QApplication.instance().removeEventFilter(self)
        if mode == 'instant':
            self.__m_phase = 'closed'  # type: str
            self.__m_menu.hide()
        else:
            self.__m_phase = 'closing'  # type: str
            self.__m_pop.tweenTo(0.0, now, self._popOut(), self.__m_easeOut, onDone=self._closed)
        self.__m_motion.kick()

    def _closed(self):
        """
        :return:
        """
        if self.__m_phase == 'closing':
            self.__m_phase = 'closed'  # type: str
            self.__m_menu.hide()

    def _pick(self, i, viaKey):
        """
        :param i: int
        :param viaKey: bool
        :return:
        """
        if 0 <= i < len(self.__m_options):
            it = self.__m_options[i]  # type: dict
            if it['value'] != self.__m_value:
                self.__m_value = it['value']  # type: str
                if not viaKey and not self.__m_reduce:
                    self.__m_swap.jump(0.0)
                    self.__m_swap.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_ease)
                self.updateGeometry()
                self.currentChanged.emit(it['value'], it)
        self._close('instant')
        self.setFocus(Qt.OtherFocusReason)

    def _rowAt(self, pos):
        """
        :param pos: (QPointF) menu-window coordinates.
        :return: int | None
        """
        i = int(floor((pos.y() - self.__m_menuRect.top() - PAD) / float(self._step())))  # type: int
        return i if 0 <= i < len(self.__m_options) and self.__m_menuRect.contains(pos) else None

    def _menuMouse(self, kind, pos):
        """
        Called by the menu window.
        :param kind: (str | unicode | QString) down / move / up / leave.
        :param pos: QPointF
        :return:
        """
        if self.__m_phase != 'open':
            return
        if kind == 'down':
            self.__m_scrub = True  # type: bool
            self._setActive(self._rowAt(pos), True)
        elif kind == 'move':
            i = self._rowAt(pos)  # type: int | None
            if self.__m_scrub or i is not None:
                if i != self.__m_active:
                    self._setActive(i)
        elif kind == 'up' and self.__m_scrub:
            self.__m_scrub = False  # type: bool
            i = self._rowAt(pos)  # type: int | None
            if i is not None:
                self._pick(i, False)
            elif not self.__m_rememberPosition:
                self._setActive(None)
        elif kind == 'leave' and not self.__m_scrub and not self.__m_rememberPosition:
            self._setActive(None)

    def _frame(self, now, dt):
        """
        :param now: float | int
        :param dt: float | int
        :return: bool
        """
        if self.__m_menu.isVisible():
            self.__m_menu.update()
        return False

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        r = self._chipRect()  # type: QRectF
        return QSize(int(r.width() + 1.999), self._S()[0] + 2)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return self.sizeHint()

    def eventFilter(self, obj, event):
        """
        Close on outside presses and when the window moves / deactivates.
        :param obj: QObject
        :param event: QEvent
        :return: bool
        """
        t = event.type()  # type: int
        if t == QEvent.MouseButtonPress and self.__m_phase == 'open':
            gp = event.globalPos()  # type: QPoint
            inMenu = self.__m_menu.geometry().contains(gp)  # type: bool
            inChip = self._chipRect().contains(QPointF(self.mapFromGlobal(gp)))  # type: bool
            if not inMenu and not inChip:
                self._close('pop')
        elif t in (QEvent.Move, QEvent.Resize, QEvent.WindowDeactivate) and obj is self.window():
            self._close('instant')
        return super(GlideSelectWidget, self).eventFilter(obj, event)

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(GlideSelectWidget, self).changeEvent(event)
        if event.type() == QEvent.EnabledChange and not self.isEnabled():
            self._close('instant')
        elif event.type() == QEvent.FontChange:
            self._relayout()

    def hideEvent(self, event):
        """
        :param event: QHideEvent
        :return:
        """
        self._close('instant')
        super(GlideSelectWidget, self).hideEvent(event)

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        on = self._chipRect().contains(e.localPos()) and self.isEnabled()  # type: bool
        if (self.__m_hoverMv.target == 1.0) != on:
            self.__m_hoverMv.tweenTo(1.0 if on else 0.0, self.__m_motion.now(), 0.1, self.__m_ease)
            self.__m_motion.kick()
        super(GlideSelectWidget, self).mouseMoveEvent(e)

    def leaveEvent(self, e):
        """
        :param e: QEvent
        :return:
        """
        self.__m_hoverMv.tweenTo(0.0, self.__m_motion.now(), 0.1, self.__m_ease)
        self.__m_motion.kick()
        super(GlideSelectWidget, self).leaveEvent(e)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() == Qt.LeftButton and self._chipRect().contains(e.localPos()):
            self.setFocus(Qt.MouseFocusReason)
            if not self.__m_reduce:
                self.__m_press.tweenTo(0.97, self.__m_motion.now(), 0.16, self.__m_easeOut)
            if self.__m_phase == 'open':
                self._close('pop')
            else:
                self._open(False)
            e.accept()
            return
        super(GlideSelectWidget, self).mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        self.__m_press.tweenTo(1.0, self.__m_motion.now(), 0.16, self.__m_easeOut)
        self.__m_motion.kick()
        super(GlideSelectWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        k = e.key()  # type: int
        n = len(self.__m_options)  # type: int
        cur = self.__m_active if self.__m_active is not None else max(0, self._selected())  # type: int
        if self.__m_phase != 'open':
            if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_Down, Qt.Key_Up):
                self._open(True)
                e.accept()
                return
            super(GlideSelectWidget, self).keyPressEvent(e)
            return
        if k in (Qt.Key_Down, Qt.Key_Up):
            nxt = cur if self.__m_active is None else cur + (1 if k == Qt.Key_Down else -1)  # type: int
            self._setActive(min(n - 1, max(0, nxt)), True)
        elif k in (Qt.Key_Home, Qt.Key_End):
            self._setActive(0 if k == Qt.Key_Home else n - 1, True)
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._pick(cur, True)
        elif k in (Qt.Key_Escape, Qt.Key_Tab):
            self._close('instant')
            if k == Qt.Key_Tab:
                super(GlideSelectWidget, self).keyPressEvent(e)
                return
        elif e.text() and len(e.text()) == 1 and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            c = e.text().lower()  # type: str
            for kk in range(1, n + 1):
                i = (cur + kk) % n  # type: int
                if u'{}'.format(self.__m_options[i]['label']).lower().startswith(c):
                    self._setActive(i, True)
                    break
        else:
            super(GlideSelectWidget, self).keyPressEvent(e)
            return
        e.accept()

    # ---------- Painting ----------
    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        r = self._chipRect()  # type: QRectF
        sc = self.__m_press.get()  # type: float
        p.translate(r.center())
        p.scale(sc, sc)
        p.translate(-r.center())
        lit = max(clamp01(self.__m_hoverMv.get()), 1.0 if self.__m_phase == 'open' else 0.0)  # type: float
        bg = mixColor(mixColor(self.__m_highlightColor, self.__m_surfaceColor, 0.6), self.__m_surfaceColor, lit)
        path = QPainterPath()  # type: QPainterPath
        path.addRoundedRect(r, self._inner(), self._inner())
        p.fillPath(path, bg)
        s = self._selected()  # type: int
        p.setFont(self._font())
        p.setPen(self.__m_textColor)
        base = p.opacity()  # type: float
        p.setOpacity(base * (0.6 if s < 0 else lerp(0.6, 1.0, clamp01(self.__m_swap.get()))))
        tw = textWidth(self._font(), self._labelText())  # type: float
        p.drawText(QRectF(r.left() + 10, r.top(), tw + 2, r.height()), Qt.AlignLeft | Qt.AlignVCenter, self._labelText())
        p.setOpacity(base)
        box = QRectF(r.left() + 10 + tw + 6, r.center().y() - 6, 12, 12)  # type: QRectF
        p.translate(box.center())
        p.rotate(180.0 * self.__m_chev.get())
        p.translate(-box.center())
        drawIcon(p, box, 'ArrowDown01Icon', withAlpha(self.__m_textColor, 0.55), 2.5)
        p.end()

    def _paintMenu(self, p, rect):
        """
        Paint the menu window.
        :param p: QPainter
        :param rect: QRectF
        :return:
        """
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        m = self.__m_menuRect  # type: QRectF
        o = clamp01(self.__m_pop.get())  # type: float
        if o <= 0.0:
            return
        p.setOpacity(o)
        if not self.__m_reduce:
            sc = 0.95 + 0.05 * self.__m_pop.get()  # type: float
            ox = m.left() if self.__m_align == GlideSelectWidget.Left else m.right()  # type: float
            oy = m.top() if self.__m_side == 0 else m.bottom()  # type: float
            p.translate(ox, oy)
            p.scale(sc, sc)
            p.translate(-ox, -oy)
        rad = float(self.__m_radius)  # type: float
        for k in range(6):
            sh = QPainterPath()  # type: QPainterPath
            g = 2.0 + k * 2.2  # type: float
            sh.addRoundedRect(m.adjusted(-g * 0.6, -g * 0.4 + 4, g * 0.6, g * 0.6 + 4), rad + g, rad + g)
            p.fillPath(sh, QColor(0, 0, 0, 9))
        body = QPainterPath()  # type: QPainterPath
        body.addRoundedRect(m, rad, rad)
        p.fillPath(body, self.__m_surfaceColor)
        chip, row, fs = self._S()
        inner = self._inner()  # type: float
        left, width = m.left() + PAD, m.width() - 2 * PAD
        sel = self._selected()  # type: int
        live = self.__m_active is not None  # type: bool
        if sel >= 0 and not live:
            hl = QPainterPath()  # type: QPainterPath
            hl.addRoundedRect(QRectF(left, m.top() + PAD + sel * self._step(), width, row), inner, inner)
            p.fillPath(hl, withAlpha(self.__m_highlightColor, 0.6))
        po = clamp01(self.__m_pillO.get())  # type: float
        if po > 0:
            pill = QPainterPath()  # type: QPainterPath
            pill.addRoundedRect(QRectF(left, m.top() + PAD + self.__m_pillY.get(), width, row), inner, inner)
            p.save()
            p.setOpacity(p.opacity() * po)
            p.fillPath(pill, self.__m_highlightColor)
            p.restore()
        name = self._font()  # type: QFont
        tagF = self._font(-2, QFont.Normal)  # type: QFont
        for i, it in enumerate(self.__m_options):
            y = m.top() + PAD + i * self._step()  # type: float
            x0, x1 = left + 10, left + width - 8
            box = QRectF(x1 - 13, y + (row - 13) / 2.0, 13, 13)  # type: QRectF
            if i == sel:
                drawIcon(p, box, 'Tick02Icon', self.__m_accentColor, 2.5)
            x1 = box.left() - 8
            tag = it.get('tag') if self.__m_showTags else None
            if tag:
                tw = textWidth(tagF, u'{}'.format(tag))  # type: float
                p.setFont(tagF)
                p.setPen(withAlpha(self.__m_textColor, 0.55))
                p.drawText(QRectF(x1 - tw, y, tw + 1, row), Qt.AlignRight | Qt.AlignVCenter, u'{}'.format(tag))
                x1 -= tw + 8
            p.setFont(name)
            p.setPen(self.__m_textColor)
            text = QFontMetricsF(name).elidedText(u'{}'.format(it['label']), Qt.ElideRight, max(0.0, x1 - x0))
            p.drawText(QRectF(x0, y, max(0.0, x1 - x0), row), Qt.AlignLeft | Qt.AlignVCenter, text)

    # ---------- Options ----------
    def getItems(self):
        """
        :return: list
        """
        return self.__m_options

    @pyqtSlot('QVariant')
    def setItems(self, options):
        """
        :param options: list
        :return:
        """
        options = [normItem(o) for o in (options or [])]  # type: list
        self.__m_options = options  # type: list
        self._relayout()

    def getValue(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_value

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setValue(self, value):
        """
        :param value: str | unicode | QString
        :return:
        """
        value = '' if value is None else u'{}'.format(value)  # type: str
        if value == self.__m_value:
            return
        self.__m_value = value  # type: str
        self.update()

    def getPlaceholder(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_placeholder

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setPlaceholder(self, placeholder):
        """
        :param placeholder: str | unicode | QString
        :return:
        """
        placeholder = '' if placeholder is None else u'{}'.format(placeholder)  # type: str
        if placeholder == self.__m_placeholder:
            return
        self.__m_placeholder = placeholder  # type: str
        self.updateGeometry()
        self.update()

    def isShowTags(self):
        """
        :return: bool
        """
        return self.__m_showTags

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShowTags(self, showTags):
        """
        :param showTags: bool
        :return:
        """
        showTags = bool(showTags)  # type: bool
        if showTags == self.__m_showTags:
            return
        self.__m_showTags = showTags  # type: bool
        self.update()

    def getAccentColor(self):
        """
        :return: QColor
        """
        return self.__m_accentColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setAccentColor(self, accentColor):
        """
        :param accentColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        accentColor = accentColor if isinstance(accentColor, QColor) else QColor(accentColor)  # type: QColor
        if accentColor == self.__m_accentColor:
            return
        self.__m_accentColor = accentColor  # type: QColor
        self.update()

    def getSurfaceColor(self):
        """
        :return: QColor
        """
        return self.__m_surfaceColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSurfaceColor(self, surfaceColor):
        """
        :param surfaceColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        surfaceColor = surfaceColor if isinstance(surfaceColor, QColor) else QColor(surfaceColor)  # type: QColor
        if surfaceColor == self.__m_surfaceColor:
            return
        self.__m_surfaceColor = surfaceColor  # type: QColor
        self.update()

    def getHighlightColor(self):
        """
        :return: QColor
        """
        return self.__m_highlightColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setHighlightColor(self, highlightColor):
        """
        :param highlightColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        highlightColor = highlightColor if isinstance(highlightColor, QColor) else QColor(highlightColor)  # type: QColor
        if highlightColor == self.__m_highlightColor:
            return
        self.__m_highlightColor = highlightColor  # type: QColor
        self.update()

    def getTextColor(self):
        """
        :return: QColor
        """
        return self.__m_textColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setTextColor(self, textColor):
        """
        :param textColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        textColor = textColor if isinstance(textColor, QColor) else QColor(textColor)  # type: QColor
        if textColor == self.__m_textColor:
            return
        self.__m_textColor = textColor  # type: QColor
        self.update()

    def getChipSize(self):
        """
        :return: GlideSelectWidget.Size
        """
        return self.__m_size

    @pyqtSlot(Size)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setChipSize(self, size):
        """
        :param size: Size | int | str
        :return:
        """
        size = self._toSize(size)  # type: Size
        if size == self.__m_size:
            return
        self.__m_size = size  # type: Size
        self._relayout()

    def getRadius(self):
        """
        :return: int
        """
        return self.__m_radius

    @pyqtSlot(int)
    def setRadius(self, radius):
        """
        :param radius: int
        :return:
        """
        radius = max(0, int(radius))  # type: int
        if radius == self.__m_radius:
            return
        self.__m_radius = radius  # type: int
        self.update()

    def getMenuWidth(self):
        """
        :return: int
        """
        return self.__m_menuWidth

    @pyqtSlot(int)
    def setMenuWidth(self, menuWidth):
        """
        :param menuWidth: int
        :return:
        """
        menuWidth = max(40, int(menuWidth))  # type: int
        if menuWidth == self.__m_menuWidth:
            return
        self.__m_menuWidth = menuWidth  # type: int
        self.update()

    def getPlacement(self):
        """
        :return: GlideSelectWidget.Placement
        """
        return self.__m_placement

    @pyqtSlot(Placement)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setPlacement(self, placement):
        """
        :param placement: Placement | int | str
        :return:
        """
        placement = self._toPlacement(placement)  # type: GlideSelectWidget.Placement
        if placement == self.__m_placement:
            return
        self.__m_placement = placement  # type: GlideSelectWidget.Placement
        self.update()

    def getAlign(self):
        """
        :return: GlideSelectWidget.Align
        """
        return self.__m_align

    @pyqtSlot(Align)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setAlign(self, align):
        """
        :param align: Align | int | str
        :return:
        """
        align = self._toAlign(align)  # type: Align
        if align == self.__m_align:
            return
        self.__m_align = align  # type: Align
        self.update()

    def getPopDuration(self):
        """
        :return: int
        """
        return self.__m_popDuration

    @pyqtSlot(int)
    def setPopDuration(self, popDuration):
        """
        :param popDuration: int
        :return:
        """
        popDuration = max(0, int(popDuration))  # type: int
        if popDuration == self.__m_popDuration:
            return
        self.__m_popDuration = popDuration  # type: int
        self.update()

    def getGlideDuration(self):
        """
        :return: int
        """
        return self.__m_glideDuration

    @pyqtSlot(int)
    def setGlideDuration(self, glideDuration):
        """
        :param glideDuration: int
        :return:
        """
        glideDuration = max(0, int(glideDuration))  # type: int
        if glideDuration == self.__m_glideDuration:
            return
        self.__m_glideDuration = glideDuration  # type: int
        self.update()

    def isRememberPosition(self):
        """
        :return: bool
        """
        return self.__m_rememberPosition

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setRememberPosition(self, rememberPosition):
        """
        :param rememberPosition: bool
        :return:
        """
        rememberPosition = bool(rememberPosition)  # type: bool
        if rememberPosition == self.__m_rememberPosition:
            return
        self.__m_rememberPosition = rememberPosition  # type: bool
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    def getAriaLabel(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_ariaLabel

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setAriaLabel(self, ariaLabel):
        """
        :param ariaLabel: str | unicode | QString
        :return:
        """
        ariaLabel = '' if ariaLabel is None else u'{}'.format(ariaLabel)  # type: str
        if ariaLabel == self.__m_ariaLabel:
            return
        self.__m_ariaLabel = ariaLabel  # type: str
        self.setAccessibleName(self.__m_ariaLabel)

    # ---------- Properties ----------
    Q_ENUMS(Size)
    Q_ENUMS(Placement)
    Q_ENUMS(Align)
    items = pyqtProperty('QVariant', fget=getItems, fset=setItems)  # type: pyqtProperty
    value = pyqtProperty('QString', fget=getValue, fset=setValue)  # type: pyqtProperty
    placeholder = pyqtProperty('QString', fget=getPlaceholder, fset=setPlaceholder)  # type: pyqtProperty
    showTags = pyqtProperty(bool, fget=isShowTags, fset=setShowTags)  # type: pyqtProperty
    accentColor = pyqtProperty(QColor, fget=getAccentColor, fset=setAccentColor)  # type: pyqtProperty
    surfaceColor = pyqtProperty(QColor, fget=getSurfaceColor, fset=setSurfaceColor)  # type: pyqtProperty
    highlightColor = pyqtProperty(QColor, fget=getHighlightColor, fset=setHighlightColor)  # type: pyqtProperty
    textColor = pyqtProperty(QColor, fget=getTextColor, fset=setTextColor)  # type: pyqtProperty
    chipSize = pyqtProperty(Size, fget=getChipSize, fset=setChipSize)  # type: pyqtProperty
    radius = pyqtProperty(int, fget=getRadius, fset=setRadius)  # type: pyqtProperty
    menuWidth = pyqtProperty(int, fget=getMenuWidth, fset=setMenuWidth)  # type: pyqtProperty
    placement = pyqtProperty(Placement, fget=getPlacement, fset=setPlacement)  # type: pyqtProperty
    align = pyqtProperty(Align, fget=getAlign, fset=setAlign)  # type: pyqtProperty
    popDuration = pyqtProperty(int, fget=getPopDuration, fset=setPopDuration)  # type: pyqtProperty
    glideDuration = pyqtProperty(int, fget=getGlideDuration, fset=setGlideDuration)  # type: pyqtProperty
    rememberPosition = pyqtProperty(bool, fget=isRememberPosition, fset=setRememberPosition)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
    ariaLabel = pyqtProperty('QString', fget=getAriaLabel, fset=setAriaLabel)  # type: pyqtProperty
