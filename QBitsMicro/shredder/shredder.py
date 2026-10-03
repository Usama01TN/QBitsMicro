# -*- coding: utf-8 -*-
"""
ShredderWidget: a drag-to-shred list, ported from React Bits "Shredder" (Micro).
- Rows stack up from a slit (bottom-anchored list). Press a row to lift it (scale `lift`, drop shadow) and
  drag it: the other rows spring aside (FLIP, stack spring 320 / 22) to show where it will land, with
  hysteresis between neighbours. Release above the slit to drop it there (reordered()).
- Push a row `bite` px past the slit (autoFeed) - or release it over the slit - and the rollers grab it:
  it is pulled through with an initial tug (TUG x feedSpeed, decaying in 0.14 s) while the slit jitters,
  cut into stripWidth strips that hang from the slit, tear loose, curl, flutter, narrow and fade as they
  fall through fallHeight. When the row is fully through, its slot folds and shredded(item) is emitted.
- Keyboard: Tab moves between rows, Delete / Backspace carries the focused row into the slit.
- loop / loopAfterDelete / autoAnimate bring shredded rows back (for demos).
Items are dicts with a unique 'id'. Rows are painted by renderItem(painter, rect, item, index) (default:
thumbnail, title, meta, size - the original demo row); the painter's pen is preset to `color`, like CSS
inheritance. The painted row is exactly what gets cut into strips. Row heights come from itemHeight
(callable(item, index) -> px) or rowHeight.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, QElapsedTimer, pyqtSignal, pyqtSlot, \
    pyqtProperty, QEasingCurve
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QFont, QImage, QPixmap, QTransform, QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sin, cos, pi, exp, hypot, ceil, floor
from random import random
from os import environ

FOLLOW = 30.0  # type: float
SETTLE = 16.0  # type: float
TUG = 2.4  # type: float
TUG_DECAY = 0.14  # type: float
SLIT = 6.0  # type: float
OVER = 40.0  # type: float
SLIVER = 2.0  # type: float
STACK_K = 320.0  # type: float
STACK_C = 22.0  # type: float
STAGGER = 0.035  # type: float
ENTER = 22.0  # type: float
HYSTERESIS = 8.0  # type: float
FADE_IN = 0.28  # type: float
SHADOW = (14.0, 22.0, 0.22)  # type: tuple
DEG = pi / 180.0  # type: float
ROW_RADIUS = 12.0  # type: float
ROW_PAD = 6.0  # type: float
DEFAULT_SURFACE = '#27272a'  # type: str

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


def ease(a, b, dt, tau):
    """
    Exponential approach of a toward b with time constant tau.
    :param a: float | int
    :param b: float | int
    :param dt: float | int
    :param tau: float | int
    :return: float | int
    """
    return a + (b - a) * (1.0 - exp(-dt / tau))


def smooth(t):
    """
    :param t: float | int
    :return: float | int
    """
    u = clamp(t, 0.0, 1.0)  # type: float
    return u * u * (3 - 2 * u)


def pick(lo, hi):
    """
    :param lo: float | int
    :param hi: float | int
    :return: float | int
    """
    return lo + random() * (hi - lo)


def side():
    """
    :return: int
    """
    return -1 if random() < 0.5 else 1


def critSpring(p, v, target, dt, omega):
    """
    Critically damped spring step (the source's spring()).
    :param p: float | int
    :param v: float | int
    :param target: float | int
    :param dt: float | int
    :param omega: float | int
    :return: (tuple) position, velocity.
    """
    off = p - target  # type: float
    term = v + omega * off  # type: float
    decay = exp(-omega * dt)  # type: float
    return target + (off + term * dt) * decay, (v - omega * term * dt) * decay


def shapeStrip(st, length, t, tear):
    """
    Polyline of a strip: (x, y, angle) every SLIVER px from its anchor (the source's shape()).
    :param st: dict
    :param length: float | int
    :param t: (float | int) time, s.
    :param tear: float | int
    :return:
    """
    pts = []  # type: list
    x, y = st['ax'], st['ay']
    steps = int(ceil(length / SLIVER))  # type: int
    swing = (3 + 9 * st['rA']) * tear  # type: float
    pace = t * (1.6 + st['rA'] * 2.2) + st['rA'] * 6.2832  # type: float
    for j in range(steps + 1):
        d = min(j * SLIVER, length)  # type: float
        a = st['th'] + st['curl'] * d + st['amp'] * sin(d * st['freq'] + st['wave'])  # type: float
        flutter = swing * sin(d * 0.045 + pace)  # type: float
        pts.append((x + flutter * cos(a), y - flutter * sin(a), a))
        h = min(SLIVER, length - d)  # type: float
        x += sin(a) * h
        y += cos(a) * h
    st['pts'] = pts


def middleY(pts):
    """
    :param pts: list
    :return: (float | int) mean y of the polyline.
    """
    return sum(q[1] for q in pts) / len(pts) if pts else 0.0


def blurredSilhouette(img, radius):
    """
    Soft black silhouette of an image's alpha (CSS drop-shadow blur), padded by 2 * radius.
    :param img: QImage
    :param radius: (float | int) CSS blur radius, px (image pixels).
    :return: (QImage) padded by int(2 * radius) on each side.
    """
    pad = int(2 * radius)  # type: int
    W, H = img.width() + 2 * pad, img.height() + 2 * pad
    sil = QImage(W, H, QImage.Format_ARGB32_Premultiplied)  # type: QImage
    sil.fill(Qt.transparent)
    p = QPainter(sil)  # type: QPainter
    p.drawImage(pad, pad, img)
    p.setCompositionMode(QPainter.CompositionMode_SourceIn)
    p.fillRect(sil.rect(), QColor(0, 0, 0))
    p.end()
    k = max(1.0, radius / 2.5)  # type: float
    for _ in range(2):
        small = sil.scaled(max(1, int(W / k)), max(1, int(H / k)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        sil = small.scaled(W, H, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return sil


def defaultRow(p, rect, item, index):
    """
    The original demo row: 48 px thumbnail, title + meta, size; text inherits the painter pen color.
    :param p: QPainter
    :param rect: QRectF
    :param item: dict
    :param index: int
    :return:
    """
    ink = QColor(p.pen().color())  # type: QColor
    path = QPainterPath()  # type: QPainterPath
    path.addRoundedRect(rect, ROW_RADIUS, ROW_RADIUS)
    p.fillPath(path, QColor(item.get('surface', DEFAULT_SURFACE)))
    s = rect.height() - 2 * ROW_PAD  # type: float
    th = QRectF(rect.left() + ROW_PAD, rect.top() + ROW_PAD, s, s)  # type: QRectF
    tp = QPainterPath()  # type: QPainterPath
    tp.addRoundedRect(th, ROW_RADIUS - ROW_PAD, ROW_RADIUS - ROW_PAD)
    img = item.get('image')
    if isinstance(img, QPixmap):
        img = img.toImage()
    elif img is not None and not isinstance(img, QImage):
        img = QImage(u'{}'.format(img))
    if isinstance(img, QImage) and not img.isNull():
        gray = img.convertToFormat(QImage.Format_Grayscale8)  # type: QImage
        k = max(th.width() / gray.width(), th.height() / gray.height())  # type: float
        sw, sh = th.width() / k, th.height() / k
        p.save()
        p.setClipPath(tp)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(th, gray, QRectF((gray.width() - sw) / 2.0, (gray.height() - sh) / 2.0, sw, sh))
        p.restore()
    else:
        p.fillPath(tp, withAlpha(ink, 0.12))
    size = u'{}'.format(item.get('size', ''))  # type: str
    sf = QFont(p.font())  # type: QFont
    sf.setPixelSize(12)
    sizeW = QFontMetricsF(sf).horizontalAdvance(size) if size else 0.0  # type: float
    right = rect.right() - 14  # type: float
    x = th.right() + 12  # type: float
    textRight = right - (sizeW + 12 if size else 0.0)  # type: float
    tf = QFont(p.font())  # type: QFont
    tf.setPixelSize(14)
    tf.setWeight(QFont.Weight(500))
    tf.setLetterSpacing(QFont.AbsoluteSpacing, -0.14)
    block = 14 * 1.2 + 4 + 12 * 1.2  # type: float
    top = rect.center().y() - block / 2.0  # type: float
    p.setFont(tf)
    p.setPen(ink)
    title = QFontMetricsF(tf).elidedText(u'{}'.format(item.get('title', '')), Qt.ElideRight, max(0.0, textRight - x))
    p.drawText(QRectF(x, top, max(0.0, textRight - x), 14 * 1.2), Qt.AlignLeft | Qt.AlignVCenter, title)
    p.setFont(sf)
    p.setPen(withAlpha(ink, 0.5))
    p.drawText(QRectF(x, top + 14 * 1.2 + 4, max(0.0, textRight - x), 12 * 1.2), Qt.AlignLeft | Qt.AlignVCenter,
               u'{}'.format(item.get('meta', '')))
    if size:
        p.setPen(withAlpha(ink, 0.45))
        p.drawText(QRectF(right - sizeW - 1, rect.top(), sizeW + 2, rect.height()), Qt.AlignRight | Qt.AlignVCenter, size)


class ShredderWidget(QWidget):
    """
    ShredderWidget class.
    """

    shredded = pyqtSignal(object)  # type: pyqtSignal
    reordered = pyqtSignal(object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param items: (list) dicts with a unique "id", top to bottom.
        :param renderItem: (any) callable(painter, rect, item, index) | None.
        :param itemHeight: (any) callable(item, index) -> row height px | None.
        :param rowHeight: (int) row height when itemHeight is None.
        :param width: int
        :param height: int
        :param inset: int
        :param gap: int
        :param slitHeight: int
        :param fallHeight: int
        :param feedSpeed: (float | int) px / s.
        :param bite: (float | int) px past the slit before the rollers grab.
        :param autoFeed: bool
        :param stripWidth: float | int
        :param curl: float | int
        :param autoAnimate: bool
        :param loop: bool
        :param loopAfterDelete: bool
        :param dragTilt: (float | int) degrees.
        :param lift: float | int
        :param slitColor: QColor | Qt.GlobalColor | int | str | QString
        :param color: (QColor | Qt.GlobalColor | int | str | QString) ink inherited by the rows (painter pen).
        :param disabled: bool
        :param shredded: callable | None (alias: onShred)
        :param reordered: callable | None (alias: onReorder)
        :param args: any
        :param kwargs: any
        """
        items = kwargs.pop('items', [])  # type: list
        renderItem = kwargs.pop('renderItem', None)  # type: any
        itemHeight = kwargs.pop('itemHeight', None)  # type: any
        rowHeight = kwargs.pop('rowHeight', 60)  # type: int
        width = kwargs.pop('width', 340)  # type: int
        height = kwargs.pop('height', 460)  # type: int
        inset = kwargs.pop('inset', 14)  # type: int
        gap = kwargs.pop('gap', 10)  # type: int
        slitHeight = kwargs.pop('slitHeight', 4)  # type: int
        fallHeight = kwargs.pop('fallHeight', 140)  # type: int
        feedSpeed = kwargs.pop('feedSpeed', 180)  # type: float
        bite = kwargs.pop('bite', 18)  # type: float
        autoFeed = kwargs.pop('autoFeed', True)  # type: bool
        stripWidth = kwargs.pop('stripWidth', 10)  # type: float
        curl = kwargs.pop('curl', 1)  # type: float
        autoAnimate = kwargs.pop('autoAnimate', False)  # type: bool
        loop = kwargs.pop('loop', False)  # type: bool
        loopAfterDelete = kwargs.pop('loopAfterDelete', False)  # type: bool
        dragTilt = kwargs.pop('dragTilt', 6)  # type: float
        lift = kwargs.pop('lift', 1.02)  # type: float
        slitColor = kwargs.pop('slitColor', '#3f3f46')  # type: QColor
        color = kwargs.pop('color', '#f5f5f5')  # type: QColor
        disabled = kwargs.pop('disabled', False)  # type: bool
        shredded = kwargs.pop('shredded', kwargs.pop('onShred', None))  # type: callable | None
        reordered = kwargs.pop('reordered', kwargs.pop('onReorder', None))  # type: callable | None
        super(ShredderWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_items = list(items) if items is not None else []  # type: list
        self.__m_renderItem = renderItem  # type: any
        self.__m_itemHeight = itemHeight  # type: any
        self.__m_rowHeight = max(8, int(rowHeight))  # type: int
        self.__m_width = max(80, int(width))  # type: int
        self.__m_height = max(80, int(height))  # type: int
        self.__m_inset = max(0, int(inset))  # type: int
        self.__m_gap = max(0, int(gap))  # type: int
        self.__m_slitHeight = max(1, int(slitHeight))  # type: int
        self.__m_fallHeight = max(20, int(fallHeight))  # type: int
        self.__m_feedSpeed = max(1.0, float(feedSpeed))  # type: float
        self.__m_bite = float(bite)  # type: float
        self.__m_autoFeed = bool(autoFeed)  # type: bool
        self.__m_stripWidth = float(stripWidth)  # type: float
        self.__m_curl = float(curl)  # type: float
        self.__m_autoAnimate = bool(autoAnimate)  # type: bool
        self.__m_loop = bool(loop)  # type: bool
        self.__m_loopAfterDelete = bool(loopAfterDelete)  # type: bool
        self.__m_dragTilt = float(dragTilt)  # type: float
        self.__m_lift = float(lift)  # type: float
        self.__m_slitColor = slitColor if isinstance(slitColor, QColor) else QColor(slitColor)  # type: QColor
        self.__m_color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        if callable(shredded):
            self.shredded.connect(shredded)
        if callable(reordered):
            self.reordered.connect(reordered)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_ease = bezierEasing(0.25, 0.1, 0.25, 1.0)  # type: QEasingCurve
        self.__m_clock = QElapsedTimer()  # type: QElapsedTimer
        self.__m_clock.start()
        self.__m_last = 0.0  # type: float
        self.__m_t = 0.0  # type: float
        self.__m_timer = QTimer(self)  # type: QTimer
        self.__m_timer.timeout.connect(self._tick)
        self.__m_order = [it.get('id') for it in self.__m_items]  # type: list
        self.__m_state = {}  # type: dict
        self.__m_drag = None  # type: dict | None
        self.__m_feeds = []  # type: list
        self.__m_strips = []  # type: list
        self.__m_shifts = {}  # type: dict
        self.__m_fades = {}  # type: dict
        self.__m_tops = {}  # type: dict
        self.__m_focus = None  # type: any
        self.__m_pulling = False  # type: bool
        self.__m_later = []  # type: list
        self.__m_shadowCache = {}  # type: dict
        self.__m_auto = QTimer(self)  # type: QTimer
        self.__m_auto.setSingleShot(True)
        self.__m_auto.timeout.connect(self._autoStep)
        self.__m_autoStage = 'start'  # type: str
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._itemsChanged()
        self._autoChanged()
        self.setDisabled(bool(disabled))

    # ---------- Helpers: model ----------
    def _now(self):
        """
        :return: (float | int) s.
        """
        return self.__m_clock.elapsed() / 1000.0

    def _itemsChanged(self):
        """
        New items keep the internal order (React `order` state); unknown ids go after it, by input index.
        :return:
        """
        if not hasattr(self, '_ShredderWidget__m_state'):
            return
        items = list(self.__m_items)  # type: list
        rank = dict((k, i) for i, k in enumerate(self.__m_order))  # type: dict
        keyed = [(rank.get(it.get('id'), len(self.__m_order) + i), it) for i, it in enumerate(items)]  # type: list
        keyed.sort(key=lambda kv: kv[0])
        self.__m_items = [it for w, it in keyed]  # type: list
        live = set(it.get('id') for it in self.__m_items)  # type: set
        for k in list(self.__m_state):
            if k not in live:
                del self.__m_state[k]
                self.__m_shifts.pop(k, None)
                self.__m_fades.pop(k, None)
        for it in self.__m_items:
            self.__m_state.setdefault(it.get('id'), dict(gone=False, active=False, collapsed=False, feed=False))
        self._settle()

    def _keys(self):
        """
        :return: (list) ids in display order.
        """
        return [it.get('id') for it in self.__m_items]

    def _isLive(self, key):
        """
        :param key: any
        :return: bool
        """
        st = self.__m_state.get(key)  # type: dict | None
        return st is not None and not st['gone']

    def _liveKeys(self):
        """
        :return: list
        """
        return [k for k in self._keys() if self._isLive(k)]

    def _goneKeys(self):
        """
        :return: list
        """
        return [k for k in self._keys() if k in self.__m_state and self.__m_state[k]['gone']]

    def _heightOf(self, index):
        """
        :param index: int
        :return: float | int
        """
        if callable(self.__m_itemHeight):
            return float(self.__m_itemHeight(self.__m_items[index], index))
        return float(self.__m_rowHeight)

    def _root(self):
        """
        :return: (QRectF) the machine (rows, slit, fall zone); strips may overflow it by OVER on each side.
        """
        w = float(min(self.__m_width, max(40.0, self.width() - 2 * OVER)))  # type: float
        return QRectF((self.width() - w) / 2.0, (self.height() - self.__m_height) / 2.0, w, float(self.__m_height))

    def _lip(self):
        """
        :return: (float | int) top of the slit = bottom of the list, root coordinates.
        """
        return float(self.__m_height - self.__m_fallHeight - self.__m_slitHeight)

    def _slotTops(self):
        """
        Bottom-anchored list layout: collapsed / gone slots have no height and no margin.
        :return: (dict) id -> layout top (root coordinates).
        """
        sizes = []  # type: list
        for i, it in enumerate(self.__m_items):
            st = self.__m_state.get(it.get('id'), {})  # type: dict
            if st.get('gone') or st.get('collapsed'):
                sizes.append((it.get('id'), 0.0, 0.0))
            else:
                sizes.append((it.get('id'), self._heightOf(i), float(self.__m_gap)))
        y = self._lip() - sum(h + m for k, h, m in sizes)  # type: float
        tops = {}  # type: dict
        for k, h, m in sizes:
            tops[k] = y
            y += h + m
        return tops

    def _shift(self, key):
        """
        :param key: any
        :return: dict
        """
        sh = self.__m_shifts.get(key)  # type: dict | None
        if sh is None:
            sh = dict(y=0.0, v=0.0, target=0.0, delay=0.0, fade=False)
            self.__m_shifts[key] = sh
        return sh

    def _settle(self, origin=None, entering=None):
        """
        FLIP after a layout change: rows keep their visual position and spring to the new one; rows above
        `origin` start with a stagger; entering rows drop in from -ENTER and fade in.
        :param origin: any
        :param entering: set | None
        :return:
        """
        if not hasattr(self, '_ShredderWidget__m_shifts'):
            return
        tops = self._slotTops()  # type: dict
        keys = self._keys()  # type: list
        frm = keys.index(origin) if origin in keys else -1  # type: int
        active = self.__m_drag['key'] if self.__m_drag is not None else None
        hadTops = len(self.__m_tops) > 0  # type: bool
        born = 0  # type: int
        for idx, k in enumerate(keys):
            top = tops[k]  # type: float
            prev = self.__m_tops.get(k)  # type: float | None
            if k == active or self.__m_reduce:
                continue
            if (entering and k in entering) or (prev is None and hadTops):
                sh = self._shift(k)  # type: dict
                sh.update(y=-ENTER, v=0.0, target=0.0, delay=born * 0.05, fade=True)
                self.__m_fades[k] = None
                born += 1
                continue
            if prev is None:
                continue
            delta = prev - top  # type: float
            if abs(delta) < 0.5:
                continue
            sh = self._shift(k)  # type: dict
            sh['y'] += delta
            if frm >= 0:
                sh['delay'] = max(0, frm - 1 - idx) * STAGGER
        self.__m_tops = tops  # type: dict
        self._run()

    def _arrange(self, key, index):
        """
        :param key: any
        :param index: (int) position among the live rows.
        :return: (list) ids
        """
        ids = [k for k in self._keys() if k != key]  # type: list
        live = [k for k in ids if self._isLive(k)]  # type: list
        if index < len(live):
            anchor = ids.index(live[index])  # type: int
        elif live:
            anchor = ids.index(live[-1]) + 1  # type: int
        else:
            anchor = 0  # type: int
        ids.insert(anchor, key)
        return ids

    def _commit(self, ids):
        """
        :param ids: list
        :return: (bool) the order changed.
        """
        if ids == self._keys():
            return False
        self.__m_order = list(ids)  # type: list
        byId = dict((it.get('id'), it) for it in self.__m_items)  # type: dict
        self.__m_items = [byId[k] for k in ids]  # type: list
        return True

    def _run(self):
        """
        :return:
        """
        if not self.__m_timer.isActive():
            self.__m_last = self._now()  # type: float
            self.__m_timer.start(16)
        self.update()

    def _later(self, ms, fn):
        """
        :param ms: int
        :param fn: callable
        :return:
        """
        t = QTimer(self)  # type: QTimer
        t.setSingleShot(True)

        def fire():
            """
            :return:
            """
            if t in self.__m_later:
                self.__m_later.remove(t)
            t.deleteLater()
            fn()

        t.timeout.connect(fire)
        self.__m_later.append(t)
        t.start(int(ms))

    def _revive(self, keys, index=None):
        """
        :param keys: list
        :param index: (int | None) live position for a single revived row.
        :return:
        """
        if self.__m_drag is not None:
            self._later(300, lambda: self._revive(keys, index))
            return
        if index is not None and len(keys) == 1:
            self._commit(self._arrange(keys[0], index))
        entering = set()  # type: set
        for k in keys:
            st = self.__m_state.get(k)  # type: dict | None
            if st is None or not st['gone']:
                continue
            st.update(gone=False, active=False, collapsed=False, feed=False)
            entering.add(k)
        self._settle(None, entering)

    def _afterShred(self, key):
        """
        :param key: any
        :return:
        """
        if self.__m_loopAfterDelete:
            self._later(700, lambda: self._revive([key], int(floor(random() * (len(self._liveKeys()) + 1)))))
        elif self.__m_loop and not self._liveKeys():
            self._later(900, lambda: self._revive(self._goneKeys()))

    def _collapse(self, f):
        """
        The row is fully through the slit: fold its slot.
        :param f: dict
        :return:
        """
        f['consumed'] = True
        st = self.__m_state.get(f['key'])  # type: dict | None
        for sh in self.__m_shifts.values():
            sh['target'] = 0.0
        if st is not None:
            st.update(active=False, gone=True, collapsed=True, feed=False)
        self._settle(f['key'])
        self.shredded.emit(f['item'])
        self._afterShred(f['key'])

    def _consumeNow(self, key, item):
        """
        Reduced motion: the row vanishes into the slit at once.
        :param key: any
        :param item: dict
        :return:
        """
        self._collapse(dict(key=key, item=item, consumed=False, strips=0, v=0.0, ry=0.0))
        self._run()

    # ---------- Helpers: rendering of rows ----------
    def _paintRow(self, p, rect, item, index):
        """
        :param p: QPainter
        :param rect: QRectF
        :param item: dict
        :param index: int
        :return:
        """
        fn = self.__m_renderItem if callable(self.__m_renderItem) else defaultRow
        p.save()
        p.setFont(self.font())
        p.setPen(self.__m_color)
        fn(p, rect, item, index)
        p.restore()

    def _rowImage(self, item, index, W, H):
        """
        Snapshot of a painted row (what the strips are cut from).
        :return: (tuple) (QImage, scale)
        """
        s = min(3.0, max(1.0, self.devicePixelRatioF()))  # type: float
        img = QImage(int(ceil(W * s)), int(ceil(H * s)), QImage.Format_ARGB32_Premultiplied)  # type: QImage
        img.fill(Qt.transparent)
        p = QPainter(img)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        p.scale(s, s)
        self._paintRow(p, QRectF(0, 0, W, H), item, index)
        p.end()
        return img, s

    def _shadowFor(self, d):
        """
        Cached blurred silhouette of a lifted row (drop-shadow 0 14px 22px).
        :param d: dict
        :return: (tuple) (QImage, pad in image px, scale)
        """
        key = (d['key'], int(d['W']), int(d['H']))  # type: tuple
        hit = self.__m_shadowCache.get(key)  # type: tuple | None
        if hit is None:
            img, s = self._rowImage(d['item'], d['index'], d['W'], d['H'])
            sil = blurredSilhouette(img, SHADOW[1] * s)  # type: QImage
            hit = (sil, int(2 * SHADOW[1] * s), s)
            if len(self.__m_shadowCache) > 16:
                self.__m_shadowCache.clear()
            self.__m_shadowCache[key] = hit
        return hit

    # ---------- Helpers: interaction ----------
    def _begin(self, index, phase, pos=None):
        """
        Lift a row: it floats (drag / carry) while its slot collapses.
        :param index: (int) item index.
        :param phase: (str | unicode | QString) 'drag' | 'carry'.
        :param pos: (QPointF | None) pointer, root coordinates.
        :return:
        """
        if not self.isEnabled() or self.__m_drag is not None or not (0 <= index < len(self.__m_items)):
            return
        item = self.__m_items[index]  # type: dict
        key = item.get('id')
        st = self.__m_state.get(key)  # type: dict | None
        if st is None or st['gone'] or any(f['key'] == key for f in self.__m_feeds):
            return
        sh = self.__m_shifts.get(key)  # type: dict | None
        top = self.__m_tops.get(key, self._slotTops()[key]) + (sh['y'] if sh else 0.0)  # type: float
        x = float(self.__m_inset)  # type: float
        W, H = self._root().width() - 2 * self.__m_inset, self._heightOf(index)
        p = pos if pos is not None else QPointF(x, top)  # type: QPointF
        d = dict(key=key, item=item, index=index, W=W, H=H, rx=x, ry=top, tx=x, ty=top, vx=0.0, vy=0.0, tilt=0.0,
                 lift=1.0, gx=p.x() - x, gy=p.y() - top, px=p.x(), py=p.y(), ox=p.x(), oy=p.y(), moved=False,
                 j=-1, phase=phase, shadow=0.0, shadowTo=1.0)
        d['from'] = self._liveKeys().index(key)
        self.__m_drag = d  # type: dict | None
        self.__m_shifts.pop(key, None)
        st.update(active=True, collapsed=True)
        self._settle(key)
        self._run()

    def _grab(self, d):
        """
        Hand the lifted row to the rollers.
        :param d: dict
        :return:
        """
        self.__m_drag = None  # type: dict | None
        for sh in self.__m_shifts.values():
            sh['target'] = 0.0
        if self.__m_reduce:
            self._consumeNow(d['key'], d['item'])
            return
        lip = self._lip()  # type: float
        W, H = d['W'], d['H']
        over = d['ry'] + H - lip  # type: float
        ry = lip + self.__m_bite * 1.5 - H if over > self.__m_bite * 1.5 else d['ry']  # type: float
        rw = self._root().width()  # type: float
        lo, hi = self.__m_inset - SLIT, rw - self.__m_inset + SLIT - W
        n = max(1, int(round(W / max(4.0, self.__m_stripWidth))))  # type: int
        sw = floor(W / n)  # type: float
        tex, ts = self._rowImage(d['item'], d['index'], W, H)
        f = dict(key=d['key'], item=d['item'], index=d['index'], W=W, H=H, rx=d['rx'], ry=ry,
                 tx=clamp(d['rx'], min(lo, hi), max(lo, hi)), tilt=d['tilt'], lift=d['lift'], v=self.__m_feedSpeed * TUG,
                 age=0.0, tex=tex, ts=ts, consumed=False, strips=n, shadow=d['shadow'])
        self.__m_state[d['key']]['feed'] = True
        self.__m_feeds.append(f)
        c = self.__m_curl  # type: float
        for i in range(n):
            self.__m_strips.append(dict(feed=f, x=i * sw, w=(W - sw * (n - 1)) if i == n - 1 else sw, H=H, phase='attached',
                                        curl=side() * pick(0.35, 0.9) * DEG * c, amp=pick(1.5, 4) * DEG * c,
                                        freq=2 * pi / pick(34, 60), wave=pick(0, 2 * pi), rA=random(), rB=random(),
                                        speed=0.0, splay=0.0, core=1.0, rest=0.0, alpha=1.0, th=0.0, ax=0.0, ay=0.0,
                                        vx=0.0, vy=0.0, hang=0.0, pts=[], len=0.0, visible=False))
        self._run()

    def _aim(self, d):
        """
        Pick the insertion row under a dragged row (with hysteresis) and open a gap there.
        :param d: dict
        :return:
        """
        rows = []  # type: list
        keys = self._keys()  # type: list
        for i, k in enumerate(keys):
            if k == d['key'] or not self._isLive(k) or k not in self.__m_tops:
                continue
            rows.append((k, self.__m_tops[k] + self._heightOf(i) / 2.0))
        j = -1  # type: int
        if d['moved'] and d['ry'] + d['H'] < self._lip() - 8:
            cy = d['ry'] + d['H'] / 2.0  # type: float
            n = sum(1 for k, mid in rows if mid < cy)  # type: int
            if d['j'] >= 0 and n != d['j']:
                idx = n - 1 if n > d['j'] else n  # type: int
                edge = rows[idx] if 0 <= idx < len(rows) else None
                if edge is not None and abs(edge[1] - cy) < HYSTERESIS:
                    n = d['j']
            j = n
        if j == d['j']:
            return
        d['j'] = j
        for k, (key, mid) in enumerate(rows):
            self._shift(key)['target'] = -(d['H'] + self.__m_gap) if (j >= 0 and k < j) else 0.0

    def _drop(self, d):
        """
        Release above the slit: reorder, restore the slot, and let the row float home ('return').
        :param d: dict
        :return:
        """
        live = [k for k in self._liveKeys() if k != d['key']]  # type: list
        index = int(clamp(d['j'] if d['j'] >= 0 else d['from'], 0, len(live)))  # type: int
        for sh in self.__m_shifts.values():
            sh['target'] = 0.0
        changed = self._commit(self._arrange(d['key'], index))  # type: bool
        self.__m_state[d['key']]['collapsed'] = False
        self._settle()
        d['phase'] = 'return'
        if changed:
            self.reordered.emit(list(self.__m_items))

    def _rowAt(self, pos):
        """
        :param pos: (QPointF) root coordinates.
        :return: (int) item index or -1.
        """
        x = float(self.__m_inset)  # type: float
        W = self._root().width() - 2 * self.__m_inset  # type: float
        lip = self._lip()  # type: float
        if pos.y() >= lip:
            return -1
        for i, it in enumerate(self.__m_items):
            k = it.get('id')
            st = self.__m_state[k]  # type: dict
            if st['gone'] or st['active'] or k not in self.__m_tops:
                continue
            top = self.__m_tops[k] + (self.__m_shifts[k]['y'] if k in self.__m_shifts else 0.0)  # type: float
            if QRectF(x, top, W, self._heightOf(i)).contains(pos):
                return i
        return -1

    def _local(self, pos):
        """
        :param pos: QPointF
        :return: (QPointF) root coordinates.
        """
        return pos - self._root().topLeft()

    def _focusIndex(self):
        """
        :return: int
        """
        keys = self._keys()  # type: list
        return keys.index(self.__m_focus) if self.__m_focus in keys and self._isLive(self.__m_focus) else -1

    # ---------- Frame ----------
    def _tick(self):
        """
        One frame (port of the source tick()).
        :return:
        """
        now = self._now()  # type: float
        dt = clamp(now - self.__m_last, 0.0, 0.05)  # type: float
        self.__m_last = now  # type: float
        self.__m_t += dt
        lip = self._lip()  # type: float
        rw = self._root().width()  # type: float
        d = self.__m_drag  # type: dict | None
        if d is not None:
            ceiling = lip + self.__m_bite - d['H']  # type: float
            if d['phase'] == 'drag':
                d['tx'] = d['px'] - d['gx']
                d['ty'] = min(d['py'] - d['gy'], ceiling)
                if not d['moved'] and hypot(d['px'] - d['ox'], d['py'] - d['oy']) > 6:
                    d['moved'] = True
                self._aim(d)
            elif d['phase'] == 'carry':
                d['tx'] = (rw - d['W']) / 2.0
                d['ty'] = ceiling
            else:
                d['tx'] = float(self.__m_inset)
                d['ty'] = self._slotTops().get(d['key'], d['ty'])
            omega = FOLLOW if d['phase'] == 'drag' else SETTLE  # type: float
            d['rx'], d['vx'] = critSpring(d['rx'], d['vx'], d['tx'], dt, omega)
            d['ry'], d['vy'] = critSpring(d['ry'], d['vy'], d['ty'], dt, omega)
            lean = clamp(d['vx'] * 0.012, -self.__m_dragTilt, self.__m_dragTilt) if d['phase'] == 'drag' else 0.0
            d['tilt'] = ease(d['tilt'], lean, dt, 0.09)
            d['lift'] = ease(d['lift'], 1.0 if d['phase'] == 'return' else self.__m_lift, dt, 0.12)
            d['shadow'] = clamp01(d['shadow'] + dt / 0.24)
            over = d['ry'] + d['H'] - lip  # type: float
            bites = d['phase'] == 'carry' or (d['phase'] == 'drag' and self.__m_autoFeed)  # type: bool
            if bites and over >= self.__m_bite - 0.5:
                self._grab(d)
            else:
                still = (abs(d['rx'] - d['tx']) < 0.2 and abs(d['ry'] - d['ty']) < 0.2 and abs(d['vy']) < 2 and
                         abs(d['vx']) < 2)  # type: bool
                if d['phase'] == 'return' and still and abs(d['lift'] - 1) < 0.002 and abs(d['tilt']) < 0.05:
                    self.__m_state[d['key']].update(active=False, collapsed=False)
                    self.__m_drag = None  # type: dict | None
                    self.__m_tops = self._slotTops()  # type: dict
        pulling = False  # type: bool
        for f in list(self.__m_feeds):
            if not f['consumed']:
                pulling = True
                f['age'] += dt
                f['v'] = self.__m_feedSpeed * (1 + (TUG - 1) * exp(-f['age'] / TUG_DECAY))
                f['ry'] += f['v'] * dt
                f['rx'] = ease(f['rx'], f['tx'], dt, 0.1)
                f['tilt'] = ease(f['tilt'], 0.0, dt, 0.08)
                f['lift'] = ease(f['lift'], 1.0, dt, 0.1)
                f['shadow'] = clamp01(f['shadow'] - dt / 0.24)
                if f['ry'] >= lip:
                    self._collapse(f)
            else:
                f['ry'] += f['v'] * dt
                if f['strips'] == 0:
                    self.__m_feeds.remove(f)
        moving = False  # type: bool
        for k, sh in list(self.__m_shifts.items()):
            if k not in self.__m_state:
                del self.__m_shifts[k]
                continue
            if sh['delay'] > 0:
                sh['delay'] -= dt
                moving = True
                continue
            if sh['fade']:
                sh['fade'] = False
                self.__m_fades[k] = now
            n = int(ceil(dt * 240)) or 1  # type: int
            h = dt / n  # type: float
            for _ in range(n):
                sh['v'] += (-STACK_K * (sh['y'] - sh['target']) - STACK_C * sh['v']) * h
                sh['y'] += sh['v'] * h
            if abs(sh['y'] - sh['target']) < 0.15 and abs(sh['v']) < 4:
                sh['y'], sh['v'] = sh['target'], 0.0
                if sh['target'] == 0:
                    del self.__m_shifts[k]
            else:
                moving = True
        for k, start in list(self.__m_fades.items()):
            if start is not None and now - start >= FADE_IN:
                del self.__m_fades[k]
            else:
                moving = True
        exitY = lip + self.__m_slitHeight  # type: float
        for st in list(self.__m_strips):
            f = st['feed']  # type: dict
            length = st['H']  # type: float
            if st['phase'] == 'attached':
                top = f['ry'] - exitY  # type: float
                st['hang'] = top + st['H']
                if st['hang'] <= 0:
                    st['visible'] = False
                    moving = True
                    continue
                st['visible'] = True
                st['ax'] = f['rx'] + st['x'] + st['w'] / 2.0
                st['th'] = sin(self.__m_t * 6 + st['wave']) * 0.03 * smooth(st['hang'] / 40.0)
                if top >= 0:
                    st['phase'] = 'free'
                    st['ay'] = top
                    st['vy'] = f['v']
                    st['vx'] = pick(-20, 20)
                    st['speed'] = 150 + st['rA'] * 230
                    st['splay'] = (st['rA'] - 0.5) * 320
                    st['rest'] = side() * pick(0.15, 0.6)
                    f['strips'] -= 1
                else:
                    st['ay'] = 0.0
                    length = st['hang']
            if st['phase'] == 'free':
                tear = pow(clamp(middleY(st['pts']) / self.__m_fallHeight, 0.0, 1.0), 1.2)  # type: float
                breath = 0.85 + 0.15 * sin(self.__m_t * (1 + st['rB'] * 2) + st['rA'] * 6.2832)  # type: float
                st['vy'] = ease(st['vy'], st['speed'] * breath, dt, 0.25)
                st['vx'] = ease(st['vx'], st['splay'] * tear + (st['ax'] - rw / 2.0) * 0.25, dt, 0.4)
                st['ax'] += st['vx'] * dt
                st['ay'] += st['vy'] * dt
                st['th'] = ease(st['th'], st['rest'], dt, 0.5)
                st['core'] = 1 - smooth(tear / 0.85) * (0.8 - st['rA'] * 0.16)
                shapeStrip(st, st['H'], self.__m_t, tear)
                st['alpha'] = 1 - smooth((tear - 0.6) / 0.4)
                st['len'] = st['H']
                if st['alpha'] <= 0.01 or st['pts'][0][1] > self.__m_fallHeight:
                    self.__m_strips.remove(st)
                    continue
            else:
                st['core'] = 1.0
                shapeStrip(st, length, self.__m_t, 0.0)
                st['alpha'] = 1.0
                st['len'] = length
            moving = True
        self.__m_pulling = pulling  # type: bool
        self.update()
        if not (self.__m_drag is not None or self.__m_feeds or moving):
            self.__m_timer.stop()

    # ---------- autoAnimate ----------
    def _autoChanged(self):
        """
        :return:
        """
        self.__m_auto.stop()
        if self.__m_autoAnimate:
            self.__m_autoStage = 'start'  # type: str
            self.__m_auto.start(900)

    def _idle(self):
        """
        :return: bool
        """
        return self.__m_drag is None and not self.__m_feeds and not self.__m_strips and not self.__m_shifts

    def _autoStep(self):
        """
        The source's play() loop: wait until idle, carry the bottom-most live row into the slit, repeat;
        when nothing is left, revive everything.
        :return:
        """
        if not self.__m_autoAnimate:
            return
        if self.__m_autoStage == 'revive':
            self._revive(self._goneKeys())
            self.__m_autoStage = 'loop'  # type: str
            self.__m_auto.start(1200)
            return
        if not self._idle():
            self.__m_auto.start(120)
            return
        live = self._liveKeys()  # type: list
        if not live:
            self.__m_autoStage = 'revive'  # type: str
            self.__m_auto.start(1100)
            return
        if self.isEnabled():
            self._begin(self._keys().index(live[-1]), 'carry')
        self.__m_autoStage = 'loop'  # type: str
        self.__m_auto.start(700)

    # ---------- Public API ----------
    @pyqtSlot()
    def reviveAll(self):
        """
        Bring every shredded row back (they drop in from above).
        :return:
        """
        self._revive(self._goneKeys())

    @pyqtSlot()
    def reset(self):
        """
        Drop all motion (drag, feeds, strips, shifts) and lay the rows out without animation.
        :return:
        """
        for t in self.__m_later:
            t.stop()
        self.__m_later = []  # type: list
        self.__m_drag = None  # type: dict | None
        self.__m_feeds = []  # type: list
        self.__m_strips = []  # type: list
        self.__m_shifts = {}  # type: dict
        self.__m_fades = {}  # type: dict
        for st in self.__m_state.values():
            st.update(active=False, collapsed=st['gone'], feed=False)
        self.__m_tops = self._slotTops()  # type: dict
        self.update()

    def liveItems(self):
        """
        :return: (list) rows that have not been shredded, in display order.
        """
        return [it for it in self.__m_items if self._isLive(it.get('id'))]

    @pyqtSlot(int)
    def shred(self, index):
        """
        Carry row `index` into the slit (like Delete on a focused row).
        :param index: int
        :return:
        """
        if not (0 <= index < len(self.__m_items)):
            return
        if self.__m_reduce:
            it = self.__m_items[index]  # type: dict
            if self.isEnabled() and self._isLive(it.get('id')) and not any(f['key'] == it.get('id') for f in self.__m_feeds):
                self._consumeNow(it.get('id'), it)
            return
        self._begin(index, 'carry')

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(int(self.__m_width + 2 * OVER), self.__m_height)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(160, self.__m_height)

    def resizeEvent(self, event):
        """
        :param event: QResizeEvent
        :return:
        """
        super(ShredderWidget, self).resizeEvent(event)
        self.__m_tops = self._slotTops()  # type: dict
        self.update()

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(ShredderWidget, self).changeEvent(event)
        if event.type() == QEvent.EnabledChange:
            self.setCursor(Qt.ArrowCursor)
            self.update()

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if e.button() != Qt.LeftButton or not self.isEnabled():
            super(ShredderWidget, self).mousePressEvent(e)
            return
        p = self._local(e.localPos())  # type: QPointF
        i = self._rowAt(p)  # type: int
        if i < 0:
            super(ShredderWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        self.__m_focus = self.__m_items[i].get('id')
        self._begin(i, 'drag', p)
        if self.__m_drag is not None:
            self.setCursor(Qt.ClosedHandCursor)
        e.accept()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        p = self._local(e.localPos())  # type: QPointF
        d = self.__m_drag  # type: dict | None
        if d is not None and d['phase'] == 'drag':
            d['px'], d['py'] = p.x(), p.y()
            self._run()
            return
        if d is None:
            self.setCursor(Qt.OpenHandCursor if (self.isEnabled() and self._rowAt(p) >= 0) else Qt.ArrowCursor)
        super(ShredderWidget, self).mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        d = self.__m_drag  # type: dict | None
        if d is None or d['phase'] != 'drag' or e.button() != Qt.LeftButton:
            super(ShredderWidget, self).mouseReleaseEvent(e)
            return
        self.setCursor(Qt.OpenHandCursor)
        if d['ry'] + d['H'] > self._lip() + 0.5:
            self._grab(d)
        else:
            self._drop(d)
        self._run()

    def focusInEvent(self, event):
        """
        Tab enters at the first live row, Backtab at the last.
        :param event: QFocusEvent
        :return:
        """
        super(ShredderWidget, self).focusInEvent(event)
        live = self._liveKeys()  # type: list
        if live and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason):
            self.__m_focus = live[0] if event.reason() == Qt.TabFocusReason else live[-1]
        elif live and self._focusIndex() < 0:
            self.__m_focus = live[0]

    def focusNextPrevChild(self, nxt):
        """
        Tab / Backtab walk the rows (each row is a tab stop, like the source's tabIndex=0 items).
        :param nxt: bool
        :return: bool
        """
        live = self._liveKeys()  # type: list
        if self.hasFocus() and live and self.__m_focus in live:
            i = live.index(self.__m_focus) + (1 if nxt else -1)  # type: int
            if 0 <= i < len(live):
                self.__m_focus = live[i]
                return True
        return super(ShredderWidget, self).focusNextPrevChild(nxt)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if not e.isAutoRepeat():
                if self._focusIndex() < 0 and self._liveKeys():
                    self.__m_focus = self._liveKeys()[0]
                i = self._focusIndex()  # type: int
                if i >= 0:
                    live = self._liveKeys()  # type: list
                    pos = live.index(self.__m_focus)  # type: int
                    self.shred(i)
                    rest = [k for k in live if k != self.__m_focus]  # type: list
                    self.__m_focus = rest[min(pos, len(rest) - 1)] if rest else None
            e.accept()
            return
        super(ShredderWidget, self).keyPressEvent(e)

    # ---------- Painting ----------
    def _drawStrip(self, p, st, origin, base):
        """
        Draw a strip as SLIVER-tall slices of the row snapshot along its polyline (the source's paintStrip()).
        :param p: QPainter
        :param st: dict
        :param origin: (QPointF) fall-zone origin, widget coordinates.
        :param base: (float | int) painter opacity to multiply with.
        :return:
        """
        f = st['feed']  # type: dict
        tex, ts = f['tex'], f['ts']
        pts = st['pts']  # type: list
        length = st['len']  # type: float
        wc = st['w'] * st['core']  # type: float
        half = wc / 2.0  # type: float
        sx = (st['x'] + (st['w'] - wc) / 2.0) * ts  # type: float
        v0 = st['H'] - length  # type: float
        p.setOpacity(base * st['alpha'])
        ox, oy = origin.x(), origin.y()
        for j in range(len(pts) - 1):
            dd = j * SLIVER  # type: float
            h = min(SLIVER, length - dd)  # type: float
            if h <= 0:
                break
            x, y, a = pts[j]
            ca, sa = cos(a), sin(a)
            p.setTransform(QTransform(ca, -sa, sa, ca, ox + x, oy + y))
            p.drawImage(QRectF(-half, 0, wc, h + 0.4), tex, QRectF(sx, (v0 + dd) * ts, wc * ts, h * ts))
        p.resetTransform()
        p.setOpacity(base)

    def _drawLifted(self, p, root, x, y, W, H, tilt, lift, shadow, key, paint):
        """
        A floating row (drag / carry / feed) with its drop shadow.
        :param p: QPainter
        :param root: QRectF
        :param x: (float | int) root coordinates.
        :param y: float | int
        :param W: float | int
        :param H: float | int
        :param tilt: (float | int) degrees.
        :param lift: (float | int) scale.
        :param shadow: (float | int) 0..1 drop-shadow amount.
        :param key: (dict) the drag / feed record (for the shadow cache).
        :param paint: callable(painter, rect)
        :return:
        """
        r = QRectF(root.left() + x, root.top() + y, W, H)  # type: QRectF
        p.save()
        p.translate(r.center())
        p.rotate(tilt)
        p.scale(lift, lift)
        p.translate(-r.center())
        if shadow > 0.001:
            sil, pad, s = self._shadowFor(key)
            pw = pad / s  # type: float
            p.save()
            p.setOpacity(p.opacity() * SHADOW[2] * shadow)
            p.drawImage(QRectF(r.left() - pw, r.top() - pw + SHADOW[0], W + 2 * pw, H + 2 * pw), sil)
            p.restore()
        paint(p, r)
        p.restore()

    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform, True)
        base = 1.0 if self.isEnabled() else 0.6  # type: float
        p.setOpacity(base)
        root = self._root()  # type: QRectF
        lip = self._lip()  # type: float
        x0 = root.left() + self.__m_inset  # type: float
        W = root.width() - 2 * self.__m_inset  # type: float
        tops = self.__m_tops or self._slotTops()  # type: dict
        now = self._now()  # type: float
        p.save()
        p.setClipRect(QRectF(0, 0, self.width(), root.top() + lip))
        for i, it in enumerate(self.__m_items):
            k = it.get('id')
            st = self.__m_state[k]  # type: dict
            if st['gone'] or st['active'] or k not in tops:
                continue
            y = root.top() + tops[k] + (self.__m_shifts[k]['y'] if k in self.__m_shifts else 0.0)  # type: float
            o = 1.0  # type: float
            if k in self.__m_fades:
                start = self.__m_fades[k]
                o = 0.0 if start is None else self.__m_ease.valueForProgress(clamp01((now - start) / FADE_IN))
            if o <= 0.0:
                continue
            p.setOpacity(base * o)
            self._paintRow(p, QRectF(x0, y, W, self._heightOf(i)), it, i)
        p.setOpacity(base)
        for f in self.__m_feeds:
            if f['consumed']:
                continue
            jitter = sin(self.__m_t * 150) * 0.5  # type: float
            self._drawLifted(p, root, f['rx'] + jitter, f['ry'], f['W'], f['H'], f['tilt'], f['lift'], f['shadow'], f,
                             lambda pp, r, img=f['tex']: pp.drawImage(r, img))
        d = self.__m_drag  # type: dict | None
        if d is not None:
            self._drawLifted(p, root, d['rx'], d['ry'], d['W'], d['H'], d['tilt'], d['lift'], d['shadow'], d,
                             lambda pp, r, dd=d: self._paintRow(pp, r, dd['item'], dd['index']))
        p.restore()
        # Fall zone (strips), then the slit on top.
        if self.__m_strips:
            origin = QPointF(root.left(), root.top() + lip + self.__m_slitHeight)  # type: QPointF
            p.save()
            p.setClipRect(QRectF(root.left() - OVER, origin.y(), root.width() + 2 * OVER, self.__m_fallHeight))
            for st in self.__m_strips:
                if st.get('visible', False) and st['pts']:
                    self._drawStrip(p, st, origin, base)
            p.restore()
        si = max(0.0, self.__m_inset - SLIT)  # type: float
        slit = QRectF(root.left() + si, root.top() + lip, root.width() - 2 * si, self.__m_slitHeight)  # type: QRectF
        if self.__m_pulling:
            slit.translate(sin(self.__m_t * 140) * 0.5, cos(self.__m_t * 97) * 0.35)
        sp = QPainterPath()  # type: QPainterPath
        sp.addRoundedRect(slit, slit.height() / 2.0, slit.height() / 2.0)
        p.fillPath(sp, self.__m_slitColor)
        p.end()

    # ---------- Options ----------
    def getItems(self):
        """
        :return: list
        """
        return self.__m_items

    @pyqtSlot('QVariant')
    def setItems(self, items):
        """
        :param items: list
        :return:
        """
        items = list(items) if items is not None else []  # type: list
        self.__m_items = items  # type: list
        self._itemsChanged()

    def getRenderItem(self):
        """
        :return: any
        """
        return self.__m_renderItem

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setRenderItem(self, renderItem):
        """
        :param renderItem: any
        :return:
        """
        renderItem = renderItem  # type: any
        self.__m_renderItem = renderItem  # type: any
        self.update()

    def getItemHeight(self):
        """
        :return: any
        """
        return self.__m_itemHeight

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setItemHeight(self, itemHeight):
        """
        :param itemHeight: any
        :return:
        """
        itemHeight = itemHeight  # type: any
        self.__m_itemHeight = itemHeight  # type: any
        self._settle()

    def getRowHeight(self):
        """
        :return: int
        """
        return self.__m_rowHeight

    @pyqtSlot(int)
    def setRowHeight(self, rowHeight):
        """
        :param rowHeight: int
        :return:
        """
        rowHeight = max(8, int(rowHeight))  # type: int
        if rowHeight == self.__m_rowHeight:
            return
        self.__m_rowHeight = rowHeight  # type: int
        self._settle()

    def getShredderWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setShredderWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(80, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self.updateGeometry()
        self.__m_tops = {}
        self._settle()

    def getShredderHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setShredderHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(80, int(height))  # type: int
        if height == self.__m_height:
            return
        self.__m_height = height  # type: int
        self.updateGeometry()
        self.__m_tops = {}
        self._settle()

    def getInset(self):
        """
        :return: int
        """
        return self.__m_inset

    @pyqtSlot(int)
    def setInset(self, inset):
        """
        :param inset: int
        :return:
        """
        inset = max(0, int(inset))  # type: int
        if inset == self.__m_inset:
            return
        self.__m_inset = inset  # type: int
        self.__m_tops = {}
        self._settle()

    def getGap(self):
        """
        :return: int
        """
        return self.__m_gap

    @pyqtSlot(int)
    def setGap(self, gap):
        """
        :param gap: int
        :return:
        """
        gap = max(0, int(gap))  # type: int
        if gap == self.__m_gap:
            return
        self.__m_gap = gap  # type: int
        self._settle()

    def getSlitHeight(self):
        """
        :return: int
        """
        return self.__m_slitHeight

    @pyqtSlot(int)
    def setSlitHeight(self, slitHeight):
        """
        :param slitHeight: int
        :return:
        """
        slitHeight = max(1, int(slitHeight))  # type: int
        if slitHeight == self.__m_slitHeight:
            return
        self.__m_slitHeight = slitHeight  # type: int
        self._settle()

    def getFallHeight(self):
        """
        :return: int
        """
        return self.__m_fallHeight

    @pyqtSlot(int)
    def setFallHeight(self, fallHeight):
        """
        :param fallHeight: int
        :return:
        """
        fallHeight = max(20, int(fallHeight))  # type: int
        if fallHeight == self.__m_fallHeight:
            return
        self.__m_fallHeight = fallHeight  # type: int
        self.__m_tops = {}
        self._settle()

    def getFeedSpeed(self):
        """
        :return: float | int
        """
        return self.__m_feedSpeed

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFeedSpeed(self, feedSpeed):
        """
        :param feedSpeed: float | int
        :return:
        """
        feedSpeed = max(1.0, float(feedSpeed))  # type: float
        if feedSpeed == self.__m_feedSpeed:
            return
        self.__m_feedSpeed = feedSpeed  # type: float
        self.update()

    def getBite(self):
        """
        :return: float | int
        """
        return self.__m_bite

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setBite(self, bite):
        """
        :param bite: float | int
        :return:
        """
        bite = float(bite)  # type: float
        if bite == self.__m_bite:
            return
        self.__m_bite = bite  # type: float
        self.update()

    def isAutoFeed(self):
        """
        :return: bool
        """
        return self.__m_autoFeed

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setAutoFeed(self, autoFeed):
        """
        :param autoFeed: bool
        :return:
        """
        autoFeed = bool(autoFeed)  # type: bool
        if autoFeed == self.__m_autoFeed:
            return
        self.__m_autoFeed = autoFeed  # type: bool
        self.update()

    def getStripWidth(self):
        """
        :return: float | int
        """
        return self.__m_stripWidth

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setStripWidth(self, stripWidth):
        """
        :param stripWidth: float | int
        :return:
        """
        stripWidth = float(stripWidth)  # type: float
        if stripWidth == self.__m_stripWidth:
            return
        self.__m_stripWidth = stripWidth  # type: float
        self.update()

    def getCurl(self):
        """
        :return: float | int
        """
        return self.__m_curl

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCurl(self, curl):
        """
        :param curl: float | int
        :return:
        """
        curl = float(curl)  # type: float
        if curl == self.__m_curl:
            return
        self.__m_curl = curl  # type: float
        self.update()

    def isAutoAnimate(self):
        """
        :return: bool
        """
        return self.__m_autoAnimate

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setAutoAnimate(self, autoAnimate):
        """
        :param autoAnimate: bool
        :return:
        """
        autoAnimate = bool(autoAnimate)  # type: bool
        if autoAnimate == self.__m_autoAnimate:
            return
        self.__m_autoAnimate = autoAnimate  # type: bool
        self._autoChanged()

    def isLoop(self):
        """
        :return: bool
        """
        return self.__m_loop

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setLoop(self, loop):
        """
        :param loop: bool
        :return:
        """
        loop = bool(loop)  # type: bool
        if loop == self.__m_loop:
            return
        self.__m_loop = loop  # type: bool
        self.update()

    def isLoopAfterDelete(self):
        """
        :return: bool
        """
        return self.__m_loopAfterDelete

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setLoopAfterDelete(self, loopAfterDelete):
        """
        :param loopAfterDelete: bool
        :return:
        """
        loopAfterDelete = bool(loopAfterDelete)  # type: bool
        if loopAfterDelete == self.__m_loopAfterDelete:
            return
        self.__m_loopAfterDelete = loopAfterDelete  # type: bool
        self.update()

    def getDragTilt(self):
        """
        :return: float | int
        """
        return self.__m_dragTilt

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setDragTilt(self, dragTilt):
        """
        :param dragTilt: float | int
        :return:
        """
        dragTilt = float(dragTilt)  # type: float
        if dragTilt == self.__m_dragTilt:
            return
        self.__m_dragTilt = dragTilt  # type: float
        self.update()

    def getLift(self):
        """
        :return: float | int
        """
        return self.__m_lift

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLift(self, lift):
        """
        :param lift: float | int
        :return:
        """
        lift = float(lift)  # type: float
        if lift == self.__m_lift:
            return
        self.__m_lift = lift  # type: float
        self.update()

    def getSlitColor(self):
        """
        :return: QColor
        """
        return self.__m_slitColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setSlitColor(self, slitColor):
        """
        :param slitColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        slitColor = slitColor if isinstance(slitColor, QColor) else QColor(slitColor)  # type: QColor
        if slitColor == self.__m_slitColor:
            return
        self.__m_slitColor = slitColor  # type: QColor
        self.update()

    def getColor(self):
        """
        :return: QColor
        """
        return self.__m_color

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setColor(self, color):
        """
        :param color: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        color = color if isinstance(color, QColor) else QColor(color)  # type: QColor
        if color == self.__m_color:
            return
        self.__m_color = color  # type: QColor
        self.update()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    items = pyqtProperty('QVariant', fget=getItems, fset=setItems)  # type: pyqtProperty
    renderItem = pyqtProperty('QVariant', fget=getRenderItem, fset=setRenderItem)  # type: pyqtProperty
    itemHeight = pyqtProperty('QVariant', fget=getItemHeight, fset=setItemHeight)  # type: pyqtProperty
    rowHeight = pyqtProperty(int, fget=getRowHeight, fset=setRowHeight)  # type: pyqtProperty
    shredderWidth = pyqtProperty(int, fget=getShredderWidth, fset=setShredderWidth)  # type: pyqtProperty
    shredderHeight = pyqtProperty(int, fget=getShredderHeight, fset=setShredderHeight)  # type: pyqtProperty
    inset = pyqtProperty(int, fget=getInset, fset=setInset)  # type: pyqtProperty
    gap = pyqtProperty(int, fget=getGap, fset=setGap)  # type: pyqtProperty
    slitHeight = pyqtProperty(int, fget=getSlitHeight, fset=setSlitHeight)  # type: pyqtProperty
    fallHeight = pyqtProperty(int, fget=getFallHeight, fset=setFallHeight)  # type: pyqtProperty
    feedSpeed = pyqtProperty(float, fget=getFeedSpeed, fset=setFeedSpeed)  # type: pyqtProperty
    bite = pyqtProperty(float, fget=getBite, fset=setBite)  # type: pyqtProperty
    autoFeed = pyqtProperty(bool, fget=isAutoFeed, fset=setAutoFeed)  # type: pyqtProperty
    stripWidth = pyqtProperty(float, fget=getStripWidth, fset=setStripWidth)  # type: pyqtProperty
    curl = pyqtProperty(float, fget=getCurl, fset=setCurl)  # type: pyqtProperty
    autoAnimate = pyqtProperty(bool, fget=isAutoAnimate, fset=setAutoAnimate)  # type: pyqtProperty
    loop = pyqtProperty(bool, fget=isLoop, fset=setLoop)  # type: pyqtProperty
    loopAfterDelete = pyqtProperty(bool, fget=isLoopAfterDelete, fset=setLoopAfterDelete)  # type: pyqtProperty
    dragTilt = pyqtProperty(float, fget=getDragTilt, fset=setDragTilt)  # type: pyqtProperty
    lift = pyqtProperty(float, fget=getLift, fset=setLift)  # type: pyqtProperty
    slitColor = pyqtProperty(QColor, fget=getSlitColor, fset=setSlitColor)  # type: pyqtProperty
    color = pyqtProperty(QColor, fget=getColor, fset=setColor)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
