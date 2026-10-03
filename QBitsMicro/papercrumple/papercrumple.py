# -*- coding: utf-8 -*-
"""
PaperCrumpleWidget: an image printed on paper you can crumple, ported from React Bits "PaperCrumple".
- The crumple is the source's own pre-simulated cloth path (edge + weakened-hinge constraints squeezed
  into a shrinking ellipsoid, layer separation, 65 sampled frames), computed once per configuration in a
  background thread and cached; the flat image shows meanwhile.
- Hold to crumple (crumpleDuration), drag the ball around (it tilts with the pointer speed), release
  to restore it, leave crease memory ('creased'), or keep it crumpled ('stay').
- three.js is replaced by a small software renderer: the mesh is transformed and projected with the same
  35 degree perspective camera, triangles are depth-sorted and drawn with an affine texture brush, then
  darkened with a hemisphere + directional light estimate (flat paper stays unlit, as in the source).
- Keyboard: hold Space / Enter, arrows move while held, Escape resets.
"""
from ManyQt.QtCore import Qt, QRectF, QPointF, QSize, QEvent, QTimer, QThread, QElapsedTimer, pyqtSignal, Q_ENUMS, \
    QCoreApplication, pyqtSlot, pyqtProperty
from ManyQt.QtGui import QPainter, QColor, QPainterPath, QImage, QPixmap, QTransform, QPolygonF, QBrush, QFont, \
    QFontMetricsF
from ManyQt.QtWidgets import QWidget
from math import sqrt, sin, cos, pi, exp, hypot, tan, radians
from atexit import register
from enum import IntEnum
from json import dumps
from os import environ

_PATH_CACHE = {}  # type: dict
_WORKERS = []  # type: list
_HOOKED = [False, False]  # type: list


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


def imul(a, b):
    """
    32-bit integer multiply (Math.imul).
    :param a: int
    :param b: int
    :return: int
    """
    return (a * b) & 0xffffffff


def randomSource(seed):
    """
    mulberry32 PRNG, bit-exact with the source.
    :param seed: int
    :return: callable -> float in [0, 1)
    """
    st = [seed & 0xffffffff]

    def r():
        """
        :return: float | int
        """
        v = (st[0] + 0x6D2B79F5) & 0xffffffff
        st[0] = v
        n = imul(v ^ (v >> 15), 1 | v)
        n = ((n + imul(n ^ (n >> 7), 61 | n)) & 0xffffffff) ^ n
        return ((n ^ (n >> 14)) & 0xffffffff) / 4294967296.0

    return r


def createPaperPath(rest, triangles, shortSide, density, sharpness, depth, seed, cancel=None):
    """
    Pre-simulate the crumple (port of the source's createPaperPath): a position-based cloth with edge
    and weakened-hinge constraints squeezed into a shrinking ellipsoid, with layer separation, sampled
    into 65 frames, then relaxed back to a flat-but-creased sheet.
    :param rest: (list[float]) flat x, y, z per vertex.
    :param triangles: (list[int]) vertex indices.
    :param shortSide: float | int
    :param density: (int) number of fold guides.
    :param sharpness: float | int
    :param depth: float | int
    :param seed: int
    :param cancel: (callable | None) returns True to abort (the result is then None).
    :return: (tuple | None) (samples: list[list[float]], creased: list[float])
    """
    count = len(rest) // 3
    points = list(rest);
    previous = list(rest);
    before = list(rest)
    edges = [];
    hinges = [];
    adjacency = {}
    random = randomSource(seed)
    guides = []
    for _ in range(density):
        a = random() * pi * 2
        guides.append((cos(a), sin(a), random() * pi * 2, random() * 0.6 + 0.4))
    for t in range(0, len(triangles), 3):
        for k in range(3):
            a = triangles[t + k];
            b = triangles[t + (k + 1) % 3];
            opp = triangles[t + (k + 2) % 3]
            key = min(a, b) * count + max(a, b)
            other = adjacency.get(key)
            if other is None:
                adjacency[key] = opp
                edges.extend((a * 3, b * 3, hypot(rest[a * 3] - rest[b * 3], rest[a * 3 + 1] - rest[b * 3 + 1])))
            else:
                c = other * 3;
                d = opp * 3
                length = hypot(rest[c] - rest[d], rest[c + 1] - rest[d + 1])
                mx = (rest[c] + rest[d]) * 0.5;
                my = (rest[c + 1] + rest[d + 1]) * 0.5
                weak = 0.0
                for gx, gy, ph, w in guides:
                    dist = abs(sin((mx * gx + my * gy) / shortSide * 4 + ph))
                    weak = max(weak, exp(-dist * dist * 80) * w)
                hinges.extend((c, d, length, 0.12 + (1 - weak) * 0.75))
    spacing = sqrt(shortSide * shortSide / count)
    thickness = shortSide * 0.008
    samples = [list(rest)]
    stepsPerFrame = 3;
    totalSteps = 64 * stepsPerFrame
    initialRadius = 0.0
    for i in range(0, len(rest), 3):
        initialRadius = max(initialRadius, hypot(rest[i] / 0.94, rest[i + 1] / 1.02))
    initialRadius *= 1.02
    P = points

    def constrain(lst, stride, stiffness, reverse):
        """
        :param lst: list
        :param stride: int
        :param stiffness: float | int
        :param reverse: bool
        :return:
        """
        n = len(lst)
        rng = range(n - stride, -1, -stride) if reverse else range(0, n, stride)
        for e in rng:
            a = lst[e];
            b = lst[e + 1]
            dx = P[b] - P[a];
            dy = P[b + 1] - P[a + 1];
            dz = P[b + 2] - P[a + 2]
            L = sqrt(dx * dx + dy * dy + dz * dz)
            if L < 1e-6: continue
            w = lst[e + 3] if stride == 4 else 1.0
            amt = (1 - lst[e + 2] / L) * 0.5 * stiffness * w
            P[a] += dx * amt;
            P[b] -= dx * amt;
            P[a + 1] += dy * amt;
            P[b + 1] -= dy * amt;
            P[a + 2] += dz * amt;
            P[b + 2] -= dz * amt

    restC = []
    for t in range(0, len(triangles), 3):
        a, b, c = triangles[t] * 3, triangles[t + 1] * 3, triangles[t + 2] * 3
        restC.append(((rest[a] + rest[b] + rest[c]) / 3.0, (rest[a + 1] + rest[b + 1] + rest[c + 1]) / 3.0))
    lim = spacing * spacing * 6

    def separate():
        """
        :return:
        """
        margin = thickness * 2
        cell = max(spacing, margin * 2)
        grid = {}
        for p in range(0, len(P), 3):
            grid.setdefault((int(P[p] // cell), int(P[p + 1] // cell), int(P[p + 2] // cell)), []).append(p)
        for ti, t in enumerate(range(0, len(triangles), 3)):
            a, b, c = triangles[t] * 3, triangles[t + 1] * 3, triangles[t + 2] * 3
            ax, ay, az = P[a], P[a + 1], P[a + 2]
            bx, by, bz = P[b] - ax, P[b + 1] - ay, P[b + 2] - az
            cx, cy, cz = P[c] - ax, P[c + 1] - ay, P[c + 2] - az
            nx = by * cz - bz * cy;
            ny = bz * cx - bx * cz;
            nz = bx * cy - by * cx
            L = sqrt(nx * nx + ny * ny + nz * nz)
            if L < 1e-7: continue
            nx /= L;
            ny /= L;
            nz /= L
            minX = min(ax, P[b], P[c]) - margin;
            maxX = max(ax, P[b], P[c]) + margin
            minY = min(ay, P[b + 1], P[c + 1]) - margin;
            maxY = max(ay, P[b + 1], P[c + 1]) + margin
            minZ = min(az, P[b + 2], P[c + 2]) - margin;
            maxZ = max(az, P[b + 2], P[c + 2]) + margin
            bb = bx * bx + by * by + bz * bz;
            cc = cx * cx + cy * cy + cz * cz;
            bc = bx * cx + by * cy + bz * cz
            det = bb * cc - bc * bc
            if det < 1e-10: continue
            rcx, rcy = restC[ti]
            for gx in range(int(minX // cell), int(maxX // cell) + 1):
                for gy in range(int(minY // cell), int(maxY // cell) + 1):
                    for gz in range(int(minZ // cell), int(maxZ // cell) + 1):
                        for p in grid.get((gx, gy, gz), ()):
                            if p == a or p == b or p == c: continue
                            px, py, pz = P[p], P[p + 1], P[p + 2]
                            if px < minX or px > maxX or py < minY or py > maxY or pz < minZ or pz > maxZ: continue
                            rx = rest[p] - rcx;
                            ry = rest[p + 1] - rcy
                            if rx * rx + ry * ry < lim: continue
                            dx, dy, dz = px - ax, py - ay, pz - az
                            dist = dx * nx + dy * ny + dz * nz
                            pd = (before[p] - before[a]) * nx + (before[p + 1] - before[a + 1]) * ny + (
                                        before[p + 2] - before[a + 2]) * nz
                            side = 1 if pd >= 0 else -1
                            if dist * side >= thickness or abs(dist) > margin: continue
                            pb = dx * bx + dy * by + dz * bz;
                            pc = dx * cx + dy * cy + dz * cz
                            u = (cc * pb - bc * pc) / det;
                            v = (bb * pc - bc * pb) / det
                            if u < 0 or v < 0 or u + v > 1: continue
                            w = 1 - u - v
                            corr = (thickness * side - dist) / (1 + w * w + u * u + v * v)
                            for axis, nn in ((0, nx), (1, ny), (2, nz)):
                                m = nn * corr
                                P[p + axis] += m;
                                P[a + axis] -= m * w;
                                P[b + axis] -= m * u;
                                P[c + axis] -= m * v

    vlim = spacing * 0.15
    for step in range(1, totalSteps + 1):
        if cancel is not None and cancel():
            return None
        prog = step / float(totalSteps)
        comp = prog * prog * (3 - 2 * prog)
        radius = initialRadius * (1 - comp) + shortSide * (0.19 - depth * 0.025) * comp
        before[:] = P
        sp = sin(prog * pi)
        for i in range(0, len(P), 3):
            x = rest[i] / shortSide;
            y = rest[i + 1] / shortSide
            buckle = 0.0
            for gx, gy, ph, w in guides:
                buckle += sin((x * gx + y * gy) * 5 + ph) * w
            for axis in (0, 1, 2):
                j = i + axis
                vel = (P[j] - previous[j]) * 0.55
                previous[j] = P[j]
                P[j] += -vlim if vel < -vlim else vlim if vel > vlim else vel
            P[i + 2] += buckle / density * shortSide * 0.0007 * sp
        hs = 0.45 * (1 - sharpness * 0.4)
        for ps in range(18):
            constrain(hinges, 4, hs, ps % 2 == 0)
            for i in range(0, len(P), 3):
                x = P[i] / 0.94;
                y = P[i + 1] / 1.02;
                z = P[i + 2] / 0.86
                d = sqrt(x * x + y * y + z * z)
                if d > radius:
                    push = (1 - radius / d) * 0.55
                    P[i] -= P[i] * push;
                    P[i + 1] -= P[i + 1] * push;
                    P[i + 2] -= P[i + 2] * push
            constrain(edges, 3, 1.0, ps % 2 != 0)
            if ps == 8 or ps == 17:
                separate()
        for h in range(0, len(hinges), 4):
            a = hinges[h];
            b = hinges[h + 1]
            L = sqrt((P[a] - P[b]) ** 2 + (P[a + 1] - P[b + 1]) ** 2 + (P[a + 2] - P[b + 2]) ** 2)
            if L < hinges[h + 2] * 0.86:
                hinges[h + 2] += (L - hinges[h + 2]) * 0.12
        if step % stepsPerFrame == 0:
            samples.append(list(P))
    folded = list(P)
    for step in range(1, 81):
        t = step / 80.0
        unf = t * t * (3 - 2 * t)
        for ps in range(12):
            for i in range(len(P)):
                tg = folded[i] + (rest[i] - folded[i]) * unf
                P[i] += (tg - P[i]) * (0.04 if i % 3 == 2 else 0.22)
            constrain(hinges, 4, 0.7, ps % 2 == 0)
            constrain(edges, 3, 1.0, ps % 2 != 0)
    return samples, list(P)


class PaperSpring(object):
    """
    Critically damped spring used by the source (advance()).
    """

    def __init__(self, value=0.0):
        """
        :param value: float | int
        """
        self.value = float(value)  # type: float
        self.target = float(value)  # type: float
        self.velocity = 0.0  # type: float

    def advance(self, dt, duration, instant):
        """
        :param dt: (float | int) s.
        :param duration: (float | int) s.
        :param instant: bool
        :return: (bool) still moving.
        """
        if instant or duration <= 0:
            self.value = self.target  # type: float
            self.velocity = 0.0  # type: float
            return False
        omega = 8.0 / max(0.06, duration)  # type: float
        offset = self.value - self.target  # type: float
        term = self.velocity + omega * offset  # type: float
        decay = exp(-omega * dt)  # type: float
        self.value = self.target + (offset + term * dt) * decay  # type: float
        self.velocity = (self.velocity - omega * term * dt) * decay  # type: float
        if abs(self.value - self.target) < 0.0001 and abs(self.velocity) < 0.001:
            self.value = self.target  # type: float
            self.velocity = 0.0  # type: float
            return False
        return True


class PathWorker(QThread):
    """
    Computes a crumple path off the GUI thread.
    """
    computed = pyqtSignal(str, object)  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param key: str | unicode | QString
        :param job: tuple
        :param args: any
        :param kwargs: any
        """
        key = kwargs.pop('key', '')  # type: str
        job = kwargs.pop('job', None)  # type: tuple | None
        super(PathWorker, self).__init__(*args, **kwargs)
        self.__m_key = key  # type: str
        self.__m_job = job  # type: tuple | None

    def run(self):
        """
        :return:
        """
        out = createPaperPath(*self.__m_job, cancel=self.isInterruptionRequested)
        if out is not None:
            self.computed.emit(self.__m_key, out)


def stopWorkers():
    """
    Interrupt and join every running crumple simulation (connected to aboutToQuit).
    :return:
    """
    for w in list(_WORKERS):
        w.requestInterruption()
        w.wait(3000)
    del _WORKERS[:]


def smoothstep(x, a, b):
    """
    :param x: float | int
    :param a: float | int
    :param b: float | int
    :return: float | int
    """
    t = min(1.0, max(0.0, (x - a) / (b - a))) if b != a else (1.0 if x >= b else 0.0)
    return t * t * (3 - 2 * t)


def affine(src, dst):
    """
    Affine QTransform mapping 3 source points onto 3 destination points.
    :param src: list[QPointF]
    :param dst: list[QPointF]
    :return: QTransform | None
    """
    (x0, y0), (x1, y1), (x2, y2) = [(p.x(), p.y()) for p in src]
    det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)  # type: float
    if abs(det) < 1e-9:
        return None
    (u0, v0), (u1, v1), (u2, v2) = [(p.x(), p.y()) for p in dst]
    a = ((u1 - u0) * (y2 - y0) - (u2 - u0) * (y1 - y0)) / det
    c = ((u2 - u0) * (x1 - x0) - (u1 - u0) * (x2 - x0)) / det
    b = ((v1 - v0) * (y2 - y0) - (v2 - v0) * (y1 - y0)) / det
    d = ((v2 - v0) * (x1 - x0) - (v1 - v0) * (x2 - x0)) / det
    dx = u0 - a * x0 - c * y0
    dy = v0 - b * x0 - d * y0
    return QTransform(a, b, c, d, dx, dy)


def convexHull(pts):
    """
    :param pts: list[tuple]
    :return: list[tuple]
    """
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        """
        :return: float | int
        """
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def srgbToLinear(c):
    """
    :param c: float | int
    :return: float | int
    """
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


class PaperCrumpleWidget(QWidget):
    """
    PaperCrumpleWidget class.
    """

    class ImageFit(IntEnum):
        """
        ImageFit enumeration class.
        """
        Cover = 0  # type: int
        Contain = 1  # type: int

    Cover = ImageFit.Cover  # type: int
    Contain = ImageFit.Contain  # type: int

    class Release(IntEnum):
        """
        Release enumeration class.
        """
        Restore = 0  # type: int
        Creased = 1  # type: int
        Stay = 2  # type: int

    Restore = Release.Restore  # type: int
    Creased = Release.Creased  # type: int
    Stay = Release.Stay  # type: int

    stateChanged = pyqtSignal('QString')  # type: pyqtSignal
    errorOccurred = pyqtSignal('QString')  # type: pyqtSignal

    def __init__(self, *args, **kwargs):
        """
        :param src: (any) image path, QImage or QPixmap.
        :param alt: str | unicode | QString
        :param backSrc: (any) image for the back, or None (plain paper).
        :param width: int
        :param height: int
        :param sceneHeight: int
        :param imageFit: ImageFit | int | str
        :param releaseBehavior: Release | int | str
        :param crumpleAmount: float | int
        :param crumpleDuration: (float | int) s.
        :param releaseDuration: (float | int) s.
        :param foldCount: int
        :param foldSharpness: float | int
        :param wrinkleDepth: float | int
        :param creaseStrength: float | int
        :param paperColor: QColor | Qt.GlobalColor | int | str | QString
        :param roughness: (float | int) kept for API parity (diffuse-only shading).
        :param paperTexture: (float | int) paper grain strength.
        :param lightIntensity: float | int
        :param lightAngle: (float | int) degrees.
        :param shadow: bool
        :param shadowOpacity: float | int
        :param draggable: bool
        :param dragRotation: (float | int) degrees of tilt.
        :param dragRadius: (float | int) px.
        :param returnToOrigin: bool
        :param rotation: (float | int) degrees.
        :param seed: int
        :param detail: (int) mesh detail (32 - 96).
        :param disabled: bool
        :param stateChanged: callable | None (alias: onStateChange)
        :param errorOccurred: callable | None (alias: onError)
        :param args: any
        :param kwargs: any
        """
        src = kwargs.pop('src', None)  # type: any
        alt = kwargs.pop('alt', 'Crumplable image')  # type: str
        backSrc = kwargs.pop('backSrc', None)  # type: any
        width = kwargs.pop('width', 320)  # type: int
        height = kwargs.pop('height', 400)  # type: int
        sceneHeight = kwargs.pop('sceneHeight', 560)  # type: int
        imageFit = kwargs.pop('imageFit', 'cover')  # type: ImageFit
        releaseBehavior = kwargs.pop('releaseBehavior', 'restore')  # type: Release
        crumpleAmount = kwargs.pop('crumpleAmount', 0.85)  # type: float
        crumpleDuration = kwargs.pop('crumpleDuration', 0.55)  # type: float
        releaseDuration = kwargs.pop('releaseDuration', 0.4)  # type: float
        foldCount = kwargs.pop('foldCount', 6)  # type: int
        foldSharpness = kwargs.pop('foldSharpness', 0.6)  # type: float
        wrinkleDepth = kwargs.pop('wrinkleDepth', 0.65)  # type: float
        creaseStrength = kwargs.pop('creaseStrength', 0.18)  # type: float
        paperColor = kwargs.pop('paperColor', '#f4f0e8')  # type: QColor
        roughness = kwargs.pop('roughness', 0.92)  # type: float
        paperTexture = kwargs.pop('paperTexture', 0.08)  # type: float
        lightIntensity = kwargs.pop('lightIntensity', 1.8)  # type: float
        lightAngle = kwargs.pop('lightAngle', -35)  # type: float
        shadow = kwargs.pop('shadow', True)  # type: bool
        shadowOpacity = kwargs.pop('shadowOpacity', 0.08)  # type: float
        draggable = kwargs.pop('draggable', True)  # type: bool
        dragRotation = kwargs.pop('dragRotation', 10)  # type: float
        dragRadius = kwargs.pop('dragRadius', 180)  # type: float
        returnToOrigin = kwargs.pop('returnToOrigin', True)  # type: bool
        rotation = kwargs.pop('rotation', 0)  # type: float
        seed = kwargs.pop('seed', 7)  # type: int
        detail = kwargs.pop('detail', 64)  # type: int
        disabled = kwargs.pop('disabled', False)  # type: bool
        stateChanged = kwargs.pop('stateChanged', kwargs.pop('onStateChange', None))  # type: callable | None
        errorOccurred = kwargs.pop('errorOccurred', kwargs.pop('onError', None))  # type: callable | None
        super(PaperCrumpleWidget, self).__init__(*args, **kwargs)
        # Options.
        self.__m_src = src  # type: any
        self.__m_alt = '' if alt is None else u'{}'.format(alt)  # type: str
        self.__m_backSrc = backSrc  # type: any
        self.__m_width = max(1, int(width))  # type: int
        self.__m_height = max(1, int(height))  # type: int
        self.__m_sceneHeight = max(60, int(sceneHeight))  # type: int
        self.__m_imageFit = self._toImageFit(imageFit)  # type: ImageFit
        self.__m_releaseBehavior = self._toRelease(releaseBehavior)  # type: Release
        self.__m_crumpleAmount = float(crumpleAmount)  # type: float
        self.__m_crumpleDuration = float(crumpleDuration)  # type: float
        self.__m_releaseDuration = float(releaseDuration)  # type: float
        self.__m_foldCount = min(16, max(3, int(foldCount)))  # type: int
        self.__m_foldSharpness = min(1.0, max(0.0, float(foldSharpness)))  # type: float
        self.__m_wrinkleDepth = min(2.0, max(0.0, float(wrinkleDepth)))  # type: float
        self.__m_creaseStrength = float(creaseStrength)  # type: float
        self.__m_paperColor = paperColor if isinstance(paperColor, QColor) else QColor(paperColor)  # type: QColor
        self.__m_roughness = float(roughness)  # type: float
        self.__m_paperTexture = float(paperTexture)  # type: float
        self.__m_lightIntensity = float(lightIntensity)  # type: float
        self.__m_lightAngle = float(lightAngle)  # type: float
        self.__m_shadow = bool(shadow)  # type: bool
        self.__m_shadowOpacity = float(shadowOpacity)  # type: float
        self.__m_draggable = bool(draggable)  # type: bool
        self.__m_dragRotation = float(dragRotation)  # type: float
        self.__m_dragRadius = float(dragRadius)  # type: float
        self.__m_returnToOrigin = bool(returnToOrigin)  # type: bool
        self.__m_rotation = float(rotation)  # type: float
        self.__m_seed = int(seed)  # type: int
        self.__m_detail = int(detail)  # type: int
        if callable(stateChanged):
            self.stateChanged.connect(stateChanged)
        if callable(errorOccurred):
            self.errorOccurred.connect(errorOccurred)
        self.__m_reduce = prefersReducedMotionEnv()  # type: bool
        self.__m_amount = PaperSpring()  # type: PaperSpring
        self.__m_memory = PaperSpring()  # type: PaperSpring
        self.__m_posX = PaperSpring()  # type: PaperSpring
        self.__m_posY = PaperSpring()  # type: PaperSpring
        self.__m_tiltX = PaperSpring()  # type: PaperSpring
        self.__m_tiltY = PaperSpring()  # type: PaperSpring
        self.__m_springs = [self.__m_amount, self.__m_memory, self.__m_posX, self.__m_posY, self.__m_tiltX,
                            self.__m_tiltY]
        self.__m_state = 'flat'  # type: str
        self.__m_ready = False  # type: bool
        self.__m_held = False  # type: bool
        self.__m_keyboard = False  # type: bool
        self.__m_peak = 0.0  # type: float
        self.__m_path = None  # type: tuple | None
        self.__m_key = ''  # type: str
        self.__m_workers = []  # type: list
        self.__m_mesh = None  # type: dict | None
        self.__m_front = None  # type: QImage | None
        self.__m_back = None  # type: QImage | None
        self.__m_positions = []  # type: list
        self.__m_shade = []  # type: list
        self.__m_prev = (-1.0, -1.0)  # type: tuple
        self.__m_lighting = 0.0  # type: float
        self.__m_proj = []  # type: list
        self.__m_order = []  # type: list
        self.__m_grip = ([0, 0, 0], (1.0, 0.0, 0.0))  # type: tuple
        self.__m_pointer = QPointF()  # type: QPointF
        self.__m_last = QPointF()  # type: QPointF
        self.__m_lastMove = 0.0  # type: float
        self.__m_speed = (0.0, 0.0)  # type: tuple
        self.__m_scale = 1.0  # type: float
        self.__m_clock = QElapsedTimer()  # type: QElapsedTimer
        self.__m_clock.start()
        self.__m_lastTime = 0.0  # type: float
        self.__m_timer = QTimer(self)  # type: QTimer
        self.__m_timer.timeout.connect(self._tick)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAccessibleName(self.__m_alt)
        self._rebuild()
        self.setDisabled(bool(disabled))

    @staticmethod
    def _toImageFit(value):
        """
        :param value: ImageFit | int | str
        :return: PaperCrumpleWidget.ImageFit
        """
        if hasattr(value, 'encode'):
            return {'cover': PaperCrumpleWidget.ImageFit.Cover, 'contain': PaperCrumpleWidget.ImageFit.Contain}.get(
                value.strip().lower(), PaperCrumpleWidget.ImageFit.Cover)
        return PaperCrumpleWidget.ImageFit(int(value))

    @staticmethod
    def _toRelease(value):
        """
        :param value: Release | int | str
        :return: PaperCrumpleWidget.Release
        """
        if hasattr(value, 'encode'):
            return {'restore': PaperCrumpleWidget.Release.Restore, 'creased': PaperCrumpleWidget.Release.Creased,
                    'stay': PaperCrumpleWidget.Release.Stay}.get(value.strip().lower(),
                                                                 PaperCrumpleWidget.Release.Restore)
        return PaperCrumpleWidget.Release(int(value))

    # ---------- Helpers ----------
    def _now(self):
        """
        :return: (float | int) s.
        """
        return self.__m_clock.elapsed() / 1000.0

    def _publish(self, nxt):
        """
        :param nxt: str | unicode | QString
        :return:
        """
        if nxt != self.__m_state:
            self.__m_state = nxt  # type: str
            self.stateChanged.emit(nxt)

    def _loadImage(self, src):
        """
        :param src: str | QImage | QPixmap | None
        :return: QImage | None
        """
        if src is None:
            return None
        if isinstance(src, QPixmap):
            return src.toImage()
        if isinstance(src, QImage):
            return src
        img = QImage(u'{}'.format(src))  # type: QImage
        return None if img.isNull() else img

    def _bakeTextures(self):
        """
        Fit the images onto the paper (cover / contain) and add the grain.
        :return:
        """
        aspect = self.__m_height / float(self.__m_width)  # type: float
        W = int(min(1024, self.__m_width * 2))  # type: int
        H = max(1, int(W * aspect))  # type: int
        rnd = randomSource(self.__m_seed)  # type: callable

        def bake(img, mirror):
            """
            :param img: QImage
            :param mirror: bool
            :return: QImage
            """
            out = QImage(W, H, QImage.Format_ARGB32_Premultiplied)  # type: QImage
            out.fill(Qt.transparent)
            p = QPainter(out)  # type: QPainter
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            iw, ih = float(img.width()), float(img.height())
            k = (max if self.__m_imageFit == PaperCrumpleWidget.Cover else min)(W / iw, H / ih)  # type: float
            rect = QRectF((W - iw * k) / 2.0, (H - ih * k) / 2.0, iw * k, ih * k)  # type: QRectF
            if mirror:
                p.translate(W, 0)
                p.scale(-1, 1)
            p.drawImage(rect, img)
            p.end()
            return out

        front = self._loadImage(self.__m_src)  # type: QImage | None
        if front is None:
            self.__m_front = None  # type: QImage | None
            self.__m_back = None  # type: QImage | None
            return False
        self.__m_front = bake(front, False)  # type: QImage
        back = self._loadImage(self.__m_backSrc)  # type: QImage | None
        if back is not None:
            self.__m_back = bake(back, True)  # type: QImage
        else:
            stock = QImage(W, H, QImage.Format_ARGB32_Premultiplied)  # type: QImage
            stock.fill(self.__m_paperColor)
            p = QPainter(stock)  # type: QPainter
            p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            p.drawImage(0, 0, self.__m_front)
            p.end()
            self.__m_back = stock  # type: QImage
        g = self.__m_paperTexture  # type: float
        if g > 0:
            for img in (self.__m_front, self.__m_back):
                p = QPainter(img)  # type: QPainter
                p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
                cell = max(2, W // 160)  # type: int
                for y in range(0, H, cell):
                    for x in range(0, W, cell):
                        v = 100 + int(rnd() * 155)  # type: int
                        p.fillRect(x, y, cell, cell, QColor(v, v, v, int(18 * g)))
                p.end()
        return True

    def _rebuild(self):
        """
        Rebuild mesh / textures and (re)compute the crumple path.
        :return:
        """
        if not hasattr(self, '_PaperCrumpleWidget__m_springs'):
            return
        self.__m_ready = False  # type: bool
        self._finish(True)
        for s in self.__m_springs:
            s.value = s.target = s.velocity = 0.0
        self.__m_peak = 0.0  # type: float
        self._publish('flat')
        if not self._bakeTextures():
            self.__m_mesh = None  # type: dict | None
            self.errorOccurred.emit('PaperCrumple requires an image src.')
            self.update()
            return
        pw, ph = float(self.__m_width), float(self.__m_height)
        aspect = ph / pw  # type: float
        shortSide = min(1.0, aspect)  # type: float
        resolution = int(round(clamp(self.__m_detail / 4.0, 8, 24)))  # type: int
        cols = max(8, int(round(resolution / max(1.0, aspect))))  # type: int
        rows = max(8, int(round(resolution * min(1.0, aspect))))  # type: int
        rng = randomSource(self.__m_seed)  # type: callable
        rest, uvs, idx = [], [], []
        for row in range(rows + 1):
            for col in range(cols + 1):
                index = row * (cols + 1) + col  # type: int
                u = (col + ((rng() - 0.5) * 0.5 if 0 < col < cols else 0)) / float(cols)  # type: float
                v = (row + ((rng() - 0.5) * 0.5 if 0 < row < rows else 0)) / float(rows)  # type: float
                rest += [u - 0.5, (v - 0.5) * aspect, 0.0]
                uvs.append((u, v))
                if col < cols and row < rows:
                    a, b, c = index, index + 1, index + cols + 1
                    d = c + 1  # type: int
                    idx += [a, b, d, a, d, c] if rng() > 0.5 else [a, b, c, b, d, c]
        incident = [[] for _ in range(len(uvs))]  # type: list
        for f in range(0, len(idx), 3):
            for k in range(3):
                incident[idx[f + k]].append(f // 3)
        self.__m_mesh = dict(rest=rest, uvs=uvs, idx=idx, incident=incident, aspect=aspect, shortSide=shortSide)
        self.__m_positions = list(rest)  # type: list
        self.__m_prev = (-1.0, -1.0)  # type: tuple
        key = dumps(
            [pw, ph, resolution, self.__m_foldCount, self.__m_foldSharpness, self.__m_wrinkleDepth, self.__m_seed]
        )  # type: str
        self.__m_key = key  # type: str
        if key in _PATH_CACHE:
            self._pathReady(key, _PATH_CACHE[key])
        else:
            w = PathWorker(key=key, job=(rest, idx, shortSide, self.__m_foldCount, self.__m_foldSharpness,
                                         self.__m_wrinkleDepth, self.__m_seed))  # type: PathWorker
            w.computed.connect(self._pathReady)
            w.finished.connect(lambda wk=w: _WORKERS.remove(wk) if wk in _WORKERS else None)
            _WORKERS.append(w)
            app = QCoreApplication.instance()
            if app is not None and not _HOOKED[0]:
                app.aboutToQuit.connect(stopWorkers)
                _HOOKED[0] = True
            if not _HOOKED[1]:
                register(stopWorkers)
                _HOOKED[1] = True
            w.start(QThread.LowPriority)
        self._layout()
        self.update()

    def _pathReady(self, key, path):
        """
        :param key: str | unicode | QString
        :param path: tuple
        :return:
        """
        _PATH_CACHE[key] = path
        if key != self.__m_key:
            return
        self.__m_path = path  # type: tuple | None
        self.__m_ready = True  # type: bool
        self.__m_prev = (-1.0, -1.0)  # type: tuple
        self._deform()
        self._wake()

    def _layout(self):
        """
        React resize(): paper scale and position limits.
        :return:
        """
        vw, vh = float(max(1, self.width())), float(max(1, self.height()))
        pw, ph = float(self.__m_width), float(self.__m_height)
        self.__m_scale = pw * min(1.0, max(1.0, vw - 48) / pw, max(1.0, vh - 48) / ph)  # type: float
        if not self.__m_held and self.__m_mesh:
            lx = max(0.0, (vw - self.__m_scale) / 2.0 - 16)  # type: float
            ly = max(0.0, (vh - self.__m_scale * self.__m_mesh['aspect']) / 2.0 - 16)  # type: float
            self.__m_posX.value = self.__m_posX.target = clamp(self.__m_posX.value, -lx, lx)
            self.__m_posY.value = self.__m_posY.target = clamp(self.__m_posY.value, -ly, ly)
        self._wake()

    def _deform(self):
        """
        Interpolate the path for the current amount / crease memory and shade the faces.
        :return:
        """
        m = self.__m_mesh  # type: dict | None
        if m is None:
            return
        amt, mem = self.__m_amount.value, self.__m_memory.value
        if (amt, mem) == self.__m_prev:
            return
        self.__m_prev = (amt, mem)  # type: tuple
        rest = m['rest']  # type: list
        pos = self.__m_positions  # type: list
        fold = clamp01(amt)  # type: float
        if self.__m_path is not None:
            samples, creased = self.__m_path
            fr = fold * (len(samples) - 1)  # type: float
            lo = int(fr)  # type: int
            hi = min(lo + 1, len(samples) - 1)  # type: int
            mix = fr - lo  # type: float
            A, B = samples[lo], samples[hi]
            cm = mem * (1.0 - fold)  # type: float
            for i in range(len(pos)):
                pos[i] = A[i] + (B[i] - A[i]) * mix + (creased[i] - rest[i]) * cm
        idx = m['idx']  # type: list
        fn = []  # type: list
        for f in range(0, len(idx), 3):
            a, b, c = idx[f] * 3, idx[f + 1] * 3, idx[f + 2] * 3
            bx, by, bz = pos[b] - pos[a], pos[b + 1] - pos[a + 1], pos[b + 2] - pos[a + 2]
            cx, cy, cz = pos[c] - pos[a], pos[c + 1] - pos[a + 1], pos[c + 2] - pos[a + 2]
            nx, ny, nz = by * cz - bz * cy, bz * cx - bx * cz, bx * cy - by * cx
            L = sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            fn.append((nx / L, ny / L, nz / L))
        lo_ = 0.88 - (1.0 - self.__m_foldSharpness) * 0.18  # type: float
        inc = m['incident']  # type: list
        shade = []  # type: list
        for f in range(len(fn)):
            fx, fy, fz = fn[f]
            sx = sy = sz = 0.0
            for k in range(3):
                for nb in inc[idx[f * 3 + k]]:
                    gx, gy, gz = fn[nb]
                    w = smoothstep(fx * gx + fy * gy + fz * gz, lo_, 0.98)  # type: float
                    sx += gx * w
                    sy += gy * w
                    sz += gz * w
            L = sqrt(sx * sx + sy * sy + sz * sz) or 1.0
            shade.append((sx / L, sy / L, sz / L))
        self.__m_shade = shade  # type: list
        self.__m_lighting = smoothstep(fold + mem, 0.0, 0.4)  # type: float

    def _rotation(self):
        """
        :return: (tuple) Euler XYZ angles (tiltX, tiltY, base rotation) as cos / sin pairs.
        """
        ax, ay, az = self.__m_tiltX.value, self.__m_tiltY.value, radians(self.__m_rotation)
        return cos(ax), sin(ax), cos(ay), sin(ay), cos(az), sin(az)

    @staticmethod
    def _rotate(v, r):
        """
        three.js Euler 'XYZ': Rx * Ry * Rz * v.
        :param v: tuple
        :param r: tuple
        :return: tuple
        """
        cx, sx, cy, sy, cz, sz = r
        x, y, z = v
        x, y = x * cz - y * sz, x * sz + y * cz
        x, z = x * cy + z * sy, -x * sy + z * cy
        y, z = y * cx - z * sx, y * sx + z * cx
        return x, y, z

    def _focal(self):
        """
        :return: (float | int) camera distance (35 degree fov, z = 0 plane at 1 px / unit).
        """
        return max(1, self.height()) / (2.0 * tan(radians(17.5)))

    def _project(self):
        """
        Transform and project every vertex; returns (screen points, world points).
        :return: tuple
        """
        pos = self.__m_positions  # type: list
        r = self._rotation()  # type: tuple
        s = self.__m_scale  # type: float
        px, py = self.__m_posX.value, self.__m_posY.value
        f = self._focal()  # type: float
        cx, cy = self.width() / 2.0, self.height() / 2.0
        scr, wld = [], []
        for i in range(0, len(pos), 3):
            x, y, z = self._rotate((pos[i] * s, pos[i + 1] * s, pos[i + 2] * s), r)
            x += px
            y += py
            k = f / max(1.0, f - z)  # type: float
            scr.append(QPointF(cx + x * k, cy - y * k))
            wld.append((x, y, z))
        return scr, wld

    def _tick(self):
        """
        :return:
        """
        now = self._now()  # type: float
        dt = min(0.04, now - self.__m_lastTime) if self.__m_lastTime else 1.0 / 60.0  # type: float
        self.__m_lastTime = now  # type: float
        duration = self.__m_crumpleDuration if self.__m_held else self.__m_releaseDuration  # type: float
        moving = False  # type: bool
        instant = self.__m_reduce or self.__m_keyboard  # type: bool
        for s in self.__m_springs:
            d = duration if s in (self.__m_amount, self.__m_memory) else 0.42  # type: float
            moving = s.advance(dt, d, instant) or moving
        self.__m_peak = max(self.__m_peak, self.__m_amount.value)  # type: float
        self._deform()
        if self.__m_held and not self.__m_keyboard and self.__m_draggable and self.__m_mesh:
            idx, w = self.__m_grip
            pos = self.__m_positions  # type: list
            ax = sum(pos[idx[k] * 3] * w[k] for k in range(3)) * self.__m_scale  # type: float
            ay = sum(pos[idx[k] * 3 + 1] * w[k] for k in range(3)) * self.__m_scale  # type: float
            az = sum(pos[idx[k] * 3 + 2] * w[k] for k in range(3)) * self.__m_scale  # type: float
            ax, ay, az = self._rotate((ax, ay, az), self._rotation())
            f = self._focal()  # type: float
            t = (f - az) / f  # type: float
            wx = (self.__m_pointer.x() - self.width() / 2.0) * t  # type: float
            wy = (self.height() / 2.0 - self.__m_pointer.y()) * t  # type: float
            self.__m_posX.value = self.__m_posX.target = wx - ax
            self.__m_posY.value = self.__m_posY.target = wy - ay
            self.__m_posX.velocity = self.__m_posY.velocity = 0.0
            moving = True
        self.update()
        if not moving:
            self.__m_timer.stop()
            self.__m_lastTime = 0.0  # type: float

    def _wake(self):
        """
        :return:
        """
        if not self.__m_timer.isActive():
            self.__m_lastTime = 0.0  # type: float
            self.__m_timer.start(16)
        self.update()

    def _start(self):
        """
        :return:
        """
        self.__m_held = True  # type: bool
        self.__m_peak = self.__m_amount.value  # type: float
        self.__m_amount.target = clamp01(self.__m_crumpleAmount)
        self._publish('holding')
        self._wake()

    def _finish(self, instant=False):
        """
        :param instant: bool
        :return:
        """
        if not getattr(self, '_PaperCrumpleWidget__m_held', False):
            return
        self.__m_held = False  # type: bool
        rb = self.__m_releaseBehavior  # type: int
        if rb == PaperCrumpleWidget.Stay:
            self.__m_amount.target = self.__m_amount.value
            self.__m_amount.velocity = 0.0
        else:
            self.__m_amount.target = 0.0
            self.__m_memory.target = max(self.__m_memory.value, self.__m_peak * clamp01(self.__m_creaseStrength)) \
                if rb == PaperCrumpleWidget.Creased else 0.0
        self.__m_tiltX.target = self.__m_tiltY.target = 0.0
        if self.__m_returnToOrigin and rb != PaperCrumpleWidget.Stay:
            self.__m_posX.target = self.__m_posY.target = 0.0
        else:
            pos = self.__m_positions  # type: list
            if rb == PaperCrumpleWidget.Stay and pos:
                spanX = max(pos[0::3]) - min(pos[0::3])  # type: float
                spanY = max(pos[1::3]) - min(pos[1::3])  # type: float
            else:
                spanX, spanY = 1.0, self.__m_mesh['aspect'] if self.__m_mesh else 1.0
            br = radians(self.__m_rotation)  # type: float
            hw = (abs(cos(br)) * spanX + abs(sin(br)) * spanY) * self.__m_scale / 2.0  # type: float
            hh = (abs(sin(br)) * spanX + abs(cos(br)) * spanY) * self.__m_scale / 2.0  # type: float
            lx = min(max(0.0, self.__m_dragRadius), max(0.0, self.width() / 2.0 - hw - 16))  # type: float
            ly = min(max(0.0, self.__m_dragRadius), max(0.0, self.height() / 2.0 - hh - 16))  # type: float
            coast = 0.06 if (not self.__m_reduce and not self.__m_keyboard and
                             self._now() - self.__m_lastMove < 0.09) else 0.0  # type: float
            self.__m_posX.target = clamp(self.__m_posX.value + self.__m_speed[0] * coast, -lx, lx)
            self.__m_posY.target = clamp(self.__m_posY.value - self.__m_speed[1] * coast, -ly, ly)
        if instant or self.__m_keyboard or self.__m_reduce:
            for s in self.__m_springs:
                s.advance(0, 0, True)
        self.__m_keyboard = False  # type: bool
        if rb == PaperCrumpleWidget.Stay and self.__m_amount.target > 0.001:
            self._publish('crumpled')
        elif self.__m_memory.target > 0.001:
            self._publish('creased')
        else:
            self._publish('flat')
        self._wake()

    def _hit(self, pos):
        """
        Front-most triangle under pos with its barycentric weights.
        :param pos: QPointF
        :return: tuple | None
        """
        if not self.__m_proj or not self.__m_mesh:
            return None
        idx = self.__m_mesh['idx']  # type: list
        scr = self.__m_proj  # type: list
        px, py = pos.x(), pos.y()
        for f in reversed(self.__m_order):
            a, b, c = idx[f * 3], idx[f * 3 + 1], idx[f * 3 + 2]
            A, B, C = scr[a], scr[b], scr[c]
            d = (B.y() - C.y()) * (A.x() - C.x()) + (C.x() - B.x()) * (A.y() - C.y())  # type: float
            if abs(d) < 1e-9:
                continue
            u = ((B.y() - C.y()) * (px - C.x()) + (C.x() - B.x()) * (py - C.y())) / d  # type: float
            v = ((C.y() - A.y()) * (px - C.x()) + (A.x() - C.x()) * (py - C.y())) / d  # type: float
            w = 1.0 - u - v  # type: float
            if u >= 0 and v >= 0 and w >= 0:
                return [a, b, c], (u, v, w)
        return None

    # ---------- Public API ----------
    def getState(self):
        """
        :return: (str | unicode | QString) 'flat' | 'holding' | 'crumpled' | 'creased'.
        """
        return self.__m_state

    def isReady(self):
        """
        :return: (bool) the crumple path is computed.
        """
        return self.__m_ready

    @pyqtSlot()
    def reset(self):
        """
        Flatten instantly (the source's resetKey).
        :return:
        """
        self._finish(True)
        for s in self.__m_springs:
            s.target = s.value = s.velocity = 0.0
        self.__m_peak = 0.0  # type: float
        self._publish('flat')
        self.__m_prev = (-1.0, -1.0)  # type: tuple
        self._deform()
        self._wake()

    # ---------- Qt overrides ----------
    def sizeHint(self):
        """
        :return: QSize
        """
        return QSize(max(self.__m_width + 48, 320), self.__m_sceneHeight)

    def minimumSizeHint(self):
        """
        :return: QSize
        """
        return QSize(120, self.__m_sceneHeight)

    def resizeEvent(self, event):
        """
        :param event: QResizeEvent
        :return:
        """
        super(PaperCrumpleWidget, self).resizeEvent(event)
        self._layout()

    def changeEvent(self, event):
        """
        :param event: QEvent
        :return:
        """
        super(PaperCrumpleWidget, self).changeEvent(event)
        if event.type() == QEvent.EnabledChange and not self.isEnabled():
            self._finish(True)
        elif event.type() == QEvent.ActivationChange and not self.window().isActiveWindow():
            self._finish(True)

    def focusOutEvent(self, event):
        """
        :param event: QFocusEvent
        :return:
        """
        super(PaperCrumpleWidget, self).focusOutEvent(event)
        self._finish(True)

    def mousePressEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if not self.__m_ready or self.__m_held or e.button() != Qt.LeftButton:
            super(PaperCrumpleWidget, self).mousePressEvent(e)
            return
        hit = self._hit(e.localPos())  # type: tuple | None
        if hit is None:
            super(PaperCrumpleWidget, self).mousePressEvent(e)
            return
        self.setFocus(Qt.MouseFocusReason)
        self.__m_grip = hit  # type: tuple
        self.__m_pointer = self.__m_last = e.localPos()  # type: QPointF
        self.__m_speed = (0.0, 0.0)  # type: tuple
        self.__m_lastMove = self._now()  # type: float
        self.__m_keyboard = False  # type: bool
        self.setCursor(Qt.ClosedHandCursor)
        self._start()
        e.accept()

    def mouseMoveEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if not self.__m_held or self.__m_keyboard or not self.__m_draggable:
            self.setCursor(Qt.OpenHandCursor if (self.__m_ready and self._hit(e.localPos())) else Qt.ArrowCursor)
            super(PaperCrumpleWidget, self).mouseMoveEvent(e)
            return
        now = self._now()  # type: float
        x, y = e.localPos().x(), e.localPos().y()
        dt = max(0.008, now - self.__m_lastMove)  # type: float
        self.__m_speed = ((x - self.__m_last.x()) / dt, (y - self.__m_last.y()) / dt)  # type: tuple
        self.__m_last = e.localPos()  # type: QPointF
        self.__m_lastMove = now  # type: float
        self.__m_pointer = QPointF(clamp(x, 12, self.width() - 12), clamp(y, 12, self.height() - 12))  # type: QPointF
        mt = 0.0 if self.__m_reduce else radians(clamp(self.__m_dragRotation, 0, 60))  # type: float
        self.__m_tiltX.target = clamp(self.__m_speed[1] / 1800.0, -1, 1) * mt
        self.__m_tiltY.target = clamp(self.__m_speed[0] / 1800.0, -1, 1) * mt
        self._wake()

    def mouseReleaseEvent(self, e):
        """
        :param e: QMouseEvent
        :return:
        """
        if self.__m_held and not self.__m_keyboard and e.button() == Qt.LeftButton:
            self._finish()
            self.setCursor(Qt.OpenHandCursor)
            e.accept()
            return
        super(PaperCrumpleWidget, self).mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if not self.__m_ready:
            super(PaperCrumpleWidget, self).keyPressEvent(e)
            return
        k = e.key()  # type: int
        if k == Qt.Key_Escape:
            self.reset()
        elif k in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if not e.isAutoRepeat() and not self.__m_held:
                self.__m_keyboard = True  # type: bool
                self._start()
                self.__m_amount.advance(0, 0, True)
                self.__m_peak = max(self.__m_peak, self.__m_amount.value)  # type: float
        elif self.__m_held and self.__m_keyboard and self.__m_draggable and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up,
                                                                                  Qt.Key_Down):
            st = 30 if e.modifiers() & Qt.ShiftModifier else 12  # type: int
            lim = max(0.0, self.__m_dragRadius)  # type: float
            lx, ly = min(lim, self.width() / 3.0), min(lim, self.height() / 3.0)
            dx = st if k == Qt.Key_Right else -st if k == Qt.Key_Left else 0  # type: int
            dy = st if k == Qt.Key_Up else -st if k == Qt.Key_Down else 0  # type: int
            self.__m_posX.target = clamp(self.__m_posX.target + dx, -lx, lx)
            self.__m_posY.target = clamp(self.__m_posY.target + dy, -ly, ly)
            self._wake()
        else:
            super(PaperCrumpleWidget, self).keyPressEvent(e)
            return
        e.accept()

    def keyReleaseEvent(self, e):
        """
        :param e: QKeyEvent
        :return:
        """
        if self.__m_keyboard and e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and not e.isAutoRepeat():
            self._finish(True)
            e.accept()
            return
        super(PaperCrumpleWidget, self).keyReleaseEvent(e)

    # ---------- Painting ----------
    def _lightFactor(self, n):
        """
        Hemisphere (1.35) + directional light estimate relative to flat paper, in linear space.
        :param n: (tuple) world normal.
        :return: float | int
        """
        a = radians(self.__m_lightAngle)  # type: float
        lx, ly, lz = sin(a), cos(a), 4.0
        L = sqrt(lx * lx + ly * ly + lz * lz)  # type: float
        ndl = max(0.0, (n[0] * lx + n[1] * ly + n[2] * lz) / L)  # type: float
        ground = 0.37  # type: float
        hemi = (ground + (1.0 - ground) * (0.5 * n[1] + 0.5)) * 1.35 / pi  # type: float
        return hemi + self.__m_lightIntensity * ndl / pi

    def paintEvent(self, event):
        """
        :param event: QPaintEvent
        :return:
        """
        p = QPainter(self)  # type: QPainter
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform, True)
        if not self.isEnabled():
            p.setOpacity(0.6)
        m = self.__m_mesh  # type: dict | None
        if m is None or self.__m_front is None:
            p.end()
            return
        scr, wld = self._project()
        self.__m_proj = scr  # type: list
        idx, uvs = m['idx'], m['uvs']
        nf = len(idx) // 3  # type: int
        depth = [(wld[idx[f * 3]][2] + wld[idx[f * 3 + 1]][2] + wld[idx[f * 3 + 2]][2]) for f in range(nf)]
        order = sorted(range(nf), key=depth.__getitem__)  # type: list
        self.__m_order = order  # type: list
        # Shadow: soft hull under the sheet.
        if self.__m_shadow and self.__m_shadowOpacity > 0:
            hull = convexHull([(q.x(), q.y()) for q in scr])  # type: list
            if len(hull) >= 3:
                poly = QPolygonF([QPointF(x, y) for x, y in hull])  # type: QPolygonF
                path = QPainterPath()  # type: QPainterPath
                path.addPolygon(poly)
                path.closeSubpath()
                lift = clamp01(self.__m_amount.value) * 10.0  # type: float
                a = radians(self.__m_lightAngle)  # type: float
                off = QPointF(-sin(a) * (3 + lift), 6 + lift * cos(a) * 0.5)  # type: QPointF
                p.save()
                p.setPen(Qt.NoPen)
                for k in range(6):
                    g = 1.5 + k * 2.2  # type: float
                    t = QTransform()  # type: QTransform
                    c = path.boundingRect().center() + off  # type: QPointF
                    sx = 1.0 + g / max(1.0, path.boundingRect().width())  # type: float
                    sy = 1.0 + g / max(1.0, path.boundingRect().height())  # type: float
                    t.translate(c.x(), c.y())
                    t.scale(sx, sy)
                    t.translate(-c.x() + off.x(), -c.y() + off.y())
                    p.fillPath(t.map(path), QColor(0, 0, 0, int(255 * clamp01(self.__m_shadowOpacity) * 0.22)))
                p.restore()
        # Sheet.
        dpr = self.devicePixelRatioF()  # type: float
        layer = QImage(int(self.width() * dpr), int(self.height() * dpr), QImage.Format_ARGB32_Premultiplied)
        layer.setDevicePixelRatio(dpr)
        layer.fill(Qt.transparent)
        lp = QPainter(layer)  # type: QPainter
        lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform, True)
        lp.setPen(Qt.NoPen)
        W, H = float(self.__m_front.width()), float(self.__m_front.height())
        f = self._focal()  # type: float
        rot = self._rotation()  # type: tuple
        lit = self.__m_lighting  # type: float
        flat = self._lightFactor((0.0, 0.0, 1.0))  # type: float
        shade = self.__m_shade  # type: list
        frontBrush = QBrush(self.__m_front)  # type: QBrush
        backBrush = QBrush(self.__m_back)  # type: QBrush
        for fi in order:
            a, b, c = idx[fi * 3], idx[fi * 3 + 1], idx[fi * 3 + 2]
            A, B, C = scr[a], scr[b], scr[c]
            n = self._rotate(shade[fi], rot) if fi < len(shade) else (0.0, 0.0, 1.0)  # type: tuple
            wa = wld[a]  # type: tuple
            facing = n[0] * (-wa[0]) + n[1] * (-wa[1]) + n[2] * (f - wa[2])  # type: float
            if facing < 0:
                n = (-n[0], -n[1], -n[2])
            tex = [QPointF(uvs[v][0] * W, (1.0 - uvs[v][1]) * H) for v in (a, b, c)]  # type: list
            t = affine(tex, [A, B, C])  # type: QTransform | None
            if t is None:
                continue
            cen = QPointF((A.x() + B.x() + C.x()) / 3.0, (A.y() + B.y() + C.y()) / 3.0)  # type: QPointF
            tri = QPolygonF()  # type: QPolygonF
            for q in (A, B, C):
                d = q - cen  # type: QPointF
                L = hypot(d.x(), d.y()) or 1.0
                tri.append(q + d * (0.6 / L))
            brush = QBrush(frontBrush if facing >= 0 else backBrush)  # type: QBrush
            brush.setTransform(t)
            lp.setCompositionMode(QPainter.CompositionMode_SourceOver)
            lp.setBrush(brush)
            lp.drawPolygon(tri)
            if lit > 0.001:
                k = self._lightFactor(n) / flat  # type: float
                k = 1.0 + (min(1.0, k) ** (1 / 2.2) - 1.0) * lit  # type: float
                if k < 0.999:
                    lp.setCompositionMode(QPainter.CompositionMode_SourceAtop)
                    lp.setBrush(QColor(0, 0, 0, int(255 * clamp01(1.0 - k))))
                    lp.drawPolygon(tri)
        lp.end()
        p.drawImage(QRectF(0, 0, self.width(), self.height()), layer)
        p.end()

    # ---------- Options ----------
    def getSrc(self):
        """
        :return: any
        """
        return self.__m_src

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setSrc(self, src):
        """
        :param src: any
        :return:
        """
        src = src  # type: any
        self.__m_src = src  # type: any
        self._rebuild()

    def getAlt(self):
        """
        :return: str | unicode | QString
        """
        return self.__m_alt

    @pyqtSlot('QString')
    @pyqtSlot(str)
    def setAlt(self, alt):
        """
        :param alt: str | unicode | QString
        :return:
        """
        alt = '' if alt is None else u'{}'.format(alt)  # type: str
        if alt == self.__m_alt:
            return
        self.__m_alt = alt  # type: str
        self.setAccessibleName(self.__m_alt)

    def getBackSrc(self):
        """
        :return: any
        """
        return self.__m_backSrc

    @pyqtSlot('QVariant')
    @pyqtSlot('QString')
    def setBackSrc(self, backSrc):
        """
        :param backSrc: any
        :return:
        """
        backSrc = backSrc  # type: any
        self.__m_backSrc = backSrc  # type: any
        self._rebuild()

    def getPaperWidth(self):
        """
        :return: int
        """
        return self.__m_width

    @pyqtSlot(int)
    def setPaperWidth(self, width):
        """
        :param width: int
        :return:
        """
        width = max(1, int(width))  # type: int
        if width == self.__m_width:
            return
        self.__m_width = width  # type: int
        self._rebuild()

    def getPaperHeight(self):
        """
        :return: int
        """
        return self.__m_height

    @pyqtSlot(int)
    def setPaperHeight(self, height):
        """
        :param height: int
        :return:
        """
        height = max(1, int(height))  # type: int
        if height == self.__m_height:
            return
        self.__m_height = height  # type: int
        self._rebuild()

    def getSceneHeight(self):
        """
        :return: int
        """
        return self.__m_sceneHeight

    @pyqtSlot(int)
    def setSceneHeight(self, sceneHeight):
        """
        :param sceneHeight: int
        :return:
        """
        sceneHeight = max(60, int(sceneHeight))  # type: int
        if sceneHeight == self.__m_sceneHeight:
            return
        self.__m_sceneHeight = sceneHeight  # type: int
        self.updateGeometry()
        self._layout()

    def getImageFit(self):
        """
        :return: PaperCrumpleWidget.ImageFit
        """
        return self.__m_imageFit

    @pyqtSlot(ImageFit)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setImageFit(self, imageFit):
        """
        :param imageFit: ImageFit | int | str
        :return:
        """
        imageFit = self._toImageFit(imageFit)  # type: ImageFit
        if imageFit == self.__m_imageFit:
            return
        self.__m_imageFit = imageFit  # type: ImageFit
        self._rebuild()

    def getReleaseBehavior(self):
        """
        :return: PaperCrumpleWidget.Release
        """
        return self.__m_releaseBehavior

    @pyqtSlot(Release)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setReleaseBehavior(self, releaseBehavior):
        """
        :param releaseBehavior: Release | int | str
        :return:
        """
        releaseBehavior = self._toRelease(releaseBehavior)  # type: Release
        if releaseBehavior == self.__m_releaseBehavior:
            return
        self.__m_releaseBehavior = releaseBehavior  # type: Release
        self.update()

    def getCrumpleAmount(self):
        """
        :return: float | int
        """
        return self.__m_crumpleAmount

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCrumpleAmount(self, crumpleAmount):
        """
        :param crumpleAmount: float | int
        :return:
        """
        crumpleAmount = float(crumpleAmount)  # type: float
        if crumpleAmount == self.__m_crumpleAmount:
            return
        self.__m_crumpleAmount = crumpleAmount  # type: float
        self.update()

    def getCrumpleDuration(self):
        """
        :return: float | int
        """
        return self.__m_crumpleDuration

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCrumpleDuration(self, crumpleDuration):
        """
        :param crumpleDuration: float | int
        :return:
        """
        crumpleDuration = float(crumpleDuration)  # type: float
        if crumpleDuration == self.__m_crumpleDuration:
            return
        self.__m_crumpleDuration = crumpleDuration  # type: float
        self.update()

    def getReleaseDuration(self):
        """
        :return: float | int
        """
        return self.__m_releaseDuration

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setReleaseDuration(self, releaseDuration):
        """
        :param releaseDuration: float | int
        :return:
        """
        releaseDuration = float(releaseDuration)  # type: float
        if releaseDuration == self.__m_releaseDuration:
            return
        self.__m_releaseDuration = releaseDuration  # type: float
        self.update()

    def getFoldCount(self):
        """
        :return: int
        """
        return self.__m_foldCount

    @pyqtSlot(int)
    def setFoldCount(self, foldCount):
        """
        :param foldCount: int
        :return:
        """
        foldCount = min(16, max(3, int(foldCount)))  # type: int
        if foldCount == self.__m_foldCount:
            return
        self.__m_foldCount = foldCount  # type: int
        self._rebuild()

    def getFoldSharpness(self):
        """
        :return: float | int
        """
        return self.__m_foldSharpness

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setFoldSharpness(self, foldSharpness):
        """
        :param foldSharpness: float | int
        :return:
        """
        foldSharpness = min(1.0, max(0.0, float(foldSharpness)))  # type: float
        if foldSharpness == self.__m_foldSharpness:
            return
        self.__m_foldSharpness = foldSharpness  # type: float
        self._rebuild()

    def getWrinkleDepth(self):
        """
        :return: float | int
        """
        return self.__m_wrinkleDepth

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setWrinkleDepth(self, wrinkleDepth):
        """
        :param wrinkleDepth: float | int
        :return:
        """
        wrinkleDepth = min(2.0, max(0.0, float(wrinkleDepth)))  # type: float
        if wrinkleDepth == self.__m_wrinkleDepth:
            return
        self.__m_wrinkleDepth = wrinkleDepth  # type: float
        self._rebuild()

    def getCreaseStrength(self):
        """
        :return: float | int
        """
        return self.__m_creaseStrength

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setCreaseStrength(self, creaseStrength):
        """
        :param creaseStrength: float | int
        :return:
        """
        creaseStrength = float(creaseStrength)  # type: float
        if creaseStrength == self.__m_creaseStrength:
            return
        self.__m_creaseStrength = creaseStrength  # type: float
        self.update()

    def getPaperColor(self):
        """
        :return: QColor
        """
        return self.__m_paperColor

    @pyqtSlot(QColor)
    @pyqtSlot(Qt.GlobalColor)
    @pyqtSlot(int)
    @pyqtSlot(str)
    @pyqtSlot('QString')
    def setPaperColor(self, paperColor):
        """
        :param paperColor: QColor | Qt.GlobalColor | int | str | QString
        :return:
        """
        paperColor = paperColor if isinstance(paperColor, QColor) else QColor(paperColor)  # type: QColor
        if paperColor == self.__m_paperColor:
            return
        self.__m_paperColor = paperColor  # type: QColor
        self._rebuild()

    def getRoughness(self):
        """
        :return: float | int
        """
        return self.__m_roughness

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRoughness(self, roughness):
        """
        :param roughness: float | int
        :return:
        """
        roughness = float(roughness)  # type: float
        if roughness == self.__m_roughness:
            return
        self.__m_roughness = roughness  # type: float
        self.update()

    def getPaperTexture(self):
        """
        :return: float | int
        """
        return self.__m_paperTexture

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setPaperTexture(self, paperTexture):
        """
        :param paperTexture: float | int
        :return:
        """
        paperTexture = float(paperTexture)  # type: float
        if paperTexture == self.__m_paperTexture:
            return
        self.__m_paperTexture = paperTexture  # type: float
        self._rebuild()

    def getLightIntensity(self):
        """
        :return: float | int
        """
        return self.__m_lightIntensity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLightIntensity(self, lightIntensity):
        """
        :param lightIntensity: float | int
        :return:
        """
        lightIntensity = float(lightIntensity)  # type: float
        if lightIntensity == self.__m_lightIntensity:
            return
        self.__m_lightIntensity = lightIntensity  # type: float
        self.update()

    def getLightAngle(self):
        """
        :return: float | int
        """
        return self.__m_lightAngle

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setLightAngle(self, lightAngle):
        """
        :param lightAngle: float | int
        :return:
        """
        lightAngle = float(lightAngle)  # type: float
        if lightAngle == self.__m_lightAngle:
            return
        self.__m_lightAngle = lightAngle  # type: float
        self.update()

    def isShadow(self):
        """
        :return: bool
        """
        return self.__m_shadow

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setShadow(self, shadow):
        """
        :param shadow: bool
        :return:
        """
        shadow = bool(shadow)  # type: bool
        if shadow == self.__m_shadow:
            return
        self.__m_shadow = shadow  # type: bool
        self.update()

    def getShadowOpacity(self):
        """
        :return: float | int
        """
        return self.__m_shadowOpacity

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setShadowOpacity(self, shadowOpacity):
        """
        :param shadowOpacity: float | int
        :return:
        """
        shadowOpacity = float(shadowOpacity)  # type: float
        if shadowOpacity == self.__m_shadowOpacity:
            return
        self.__m_shadowOpacity = shadowOpacity  # type: float
        self.update()

    def isDraggable(self):
        """
        :return: bool
        """
        return self.__m_draggable

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setDraggable(self, draggable):
        """
        :param draggable: bool
        :return:
        """
        draggable = bool(draggable)  # type: bool
        if draggable == self.__m_draggable:
            return
        self.__m_draggable = draggable  # type: bool
        self.update()

    def getDragRotation(self):
        """
        :return: float | int
        """
        return self.__m_dragRotation

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setDragRotation(self, dragRotation):
        """
        :param dragRotation: float | int
        :return:
        """
        dragRotation = float(dragRotation)  # type: float
        if dragRotation == self.__m_dragRotation:
            return
        self.__m_dragRotation = dragRotation  # type: float
        self.update()

    def getDragRadius(self):
        """
        :return: float | int
        """
        return self.__m_dragRadius

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setDragRadius(self, dragRadius):
        """
        :param dragRadius: float | int
        :return:
        """
        dragRadius = float(dragRadius)  # type: float
        if dragRadius == self.__m_dragRadius:
            return
        self.__m_dragRadius = dragRadius  # type: float
        self.update()

    def isReturnToOrigin(self):
        """
        :return: bool
        """
        return self.__m_returnToOrigin

    @pyqtSlot(bool)
    @pyqtSlot(int)
    def setReturnToOrigin(self, returnToOrigin):
        """
        :param returnToOrigin: bool
        :return:
        """
        returnToOrigin = bool(returnToOrigin)  # type: bool
        if returnToOrigin == self.__m_returnToOrigin:
            return
        self.__m_returnToOrigin = returnToOrigin  # type: bool
        self.update()

    def getRotation(self):
        """
        :return: float | int
        """
        return self.__m_rotation

    @pyqtSlot('qreal')
    @pyqtSlot(float)
    @pyqtSlot(int)
    def setRotation(self, rotation):
        """
        :param rotation: float | int
        :return:
        """
        rotation = float(rotation)  # type: float
        if rotation == self.__m_rotation:
            return
        self.__m_rotation = rotation  # type: float
        self.update()

    def getSeed(self):
        """
        :return: int
        """
        return self.__m_seed

    @pyqtSlot(int)
    def setSeed(self, seed):
        """
        :param seed: int
        :return:
        """
        seed = int(seed)  # type: int
        if seed == self.__m_seed:
            return
        self.__m_seed = seed  # type: int
        self._rebuild()

    def getDetail(self):
        """
        :return: int
        """
        return self.__m_detail

    @pyqtSlot(int)
    def setDetail(self, detail):
        """
        :param detail: int
        :return:
        """
        detail = int(detail)  # type: int
        if detail == self.__m_detail:
            return
        self.__m_detail = detail  # type: int
        self._rebuild()

    def isDisabled(self):
        """
        :return: bool
        """
        return not self.isEnabled()

    # ---------- Properties ----------
    Q_ENUMS(ImageFit)
    Q_ENUMS(Release)
    src = pyqtProperty('QVariant', fget=getSrc, fset=setSrc)  # type: pyqtProperty
    alt = pyqtProperty('QString', fget=getAlt, fset=setAlt)  # type: pyqtProperty
    backSrc = pyqtProperty('QVariant', fget=getBackSrc, fset=setBackSrc)  # type: pyqtProperty
    paperWidth = pyqtProperty(int, fget=getPaperWidth, fset=setPaperWidth)  # type: pyqtProperty
    paperHeight = pyqtProperty(int, fget=getPaperHeight, fset=setPaperHeight)  # type: pyqtProperty
    sceneHeight = pyqtProperty(int, fget=getSceneHeight, fset=setSceneHeight)  # type: pyqtProperty
    imageFit = pyqtProperty(ImageFit, fget=getImageFit, fset=setImageFit)  # type: pyqtProperty
    releaseBehavior = pyqtProperty(Release, fget=getReleaseBehavior, fset=setReleaseBehavior)  # type: pyqtProperty
    crumpleAmount = pyqtProperty(float, fget=getCrumpleAmount, fset=setCrumpleAmount)  # type: pyqtProperty
    crumpleDuration = pyqtProperty(float, fget=getCrumpleDuration, fset=setCrumpleDuration)  # type: pyqtProperty
    releaseDuration = pyqtProperty(float, fget=getReleaseDuration, fset=setReleaseDuration)  # type: pyqtProperty
    foldCount = pyqtProperty(int, fget=getFoldCount, fset=setFoldCount)  # type: pyqtProperty
    foldSharpness = pyqtProperty(float, fget=getFoldSharpness, fset=setFoldSharpness)  # type: pyqtProperty
    wrinkleDepth = pyqtProperty(float, fget=getWrinkleDepth, fset=setWrinkleDepth)  # type: pyqtProperty
    creaseStrength = pyqtProperty(float, fget=getCreaseStrength, fset=setCreaseStrength)  # type: pyqtProperty
    paperColor = pyqtProperty(QColor, fget=getPaperColor, fset=setPaperColor)  # type: pyqtProperty
    roughness = pyqtProperty(float, fget=getRoughness, fset=setRoughness)  # type: pyqtProperty
    paperTexture = pyqtProperty(float, fget=getPaperTexture, fset=setPaperTexture)  # type: pyqtProperty
    lightIntensity = pyqtProperty(float, fget=getLightIntensity, fset=setLightIntensity)  # type: pyqtProperty
    lightAngle = pyqtProperty(float, fget=getLightAngle, fset=setLightAngle)  # type: pyqtProperty
    shadow = pyqtProperty(bool, fget=isShadow, fset=setShadow)  # type: pyqtProperty
    shadowOpacity = pyqtProperty(float, fget=getShadowOpacity, fset=setShadowOpacity)  # type: pyqtProperty
    draggable = pyqtProperty(bool, fget=isDraggable, fset=setDraggable)  # type: pyqtProperty
    dragRotation = pyqtProperty(float, fget=getDragRotation, fset=setDragRotation)  # type: pyqtProperty
    dragRadius = pyqtProperty(float, fget=getDragRadius, fset=setDragRadius)  # type: pyqtProperty
    returnToOrigin = pyqtProperty(bool, fget=isReturnToOrigin, fset=setReturnToOrigin)  # type: pyqtProperty
    rotation = pyqtProperty(float, fget=getRotation, fset=setRotation)  # type: pyqtProperty
    seed = pyqtProperty(int, fget=getSeed, fset=setSeed)  # type: pyqtProperty
    detail = pyqtProperty(int, fget=getDetail, fset=setDetail)  # type: pyqtProperty
    disabled = pyqtProperty(bool, fget=isDisabled, fset=QWidget.setDisabled)  # type: pyqtProperty
