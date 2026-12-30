"""The log window's finish, the Console: the bar's warm metal body, the take behind glass in a copper bezel, the takes
on a tuning dial with a needle, lamps that light at once and cool slowly, a scope of each take's voice and lit amber
readouts. Everything here is painted; style.qss dresses the stock widgets to match."""
import array, math, random, re, time, wave
from PyQt5.QtWidgets import (QWidget, QLabel, QListWidget, QCheckBox, QAbstractButton, QPushButton, QVBoxLayout,
                             QGraphicsBlurEffect, QStyle, QStyleOptionButton)
from PyQt5.QtCore import (Qt, QObject, QEvent, QTimer, QPoint, QPointF, QRect, QRectF, QSize, QVariantAnimation,
                          QEasingCurve, pyqtSignal)
from PyQt5.QtGui import (QPainter, QColor, QPen, QBrush, QFont, QFontMetricsF, QLinearGradient, QRadialGradient,
                         QPainterPath, QImage, QPixmap, QRegion, QTransform, QCursor, QTextCursor, QTextCharFormat)

AMBER, LIT, LABEL, CREAM, HOVER, DIM, MUTED, GREEN = (QColor(c) for c in (
    "#ffb54a", "#ffc46b", "#b07a35", "#f2e6d4", "#d8ccb8", "#b5aa98", "#8f8574", "#a8ff60"))
COPPER = ((0, "#ffe2c6"), (.13, "#eaa877"), (.33, "#b8703c"), (.5, "#6e3718"), (.63, "#96552a"), (.82, "#efb382"),
          (1, "#8a4a22"))
ROW = 60  # a take's height on the dial, with a long tick at its middle
EDGE = 3  # a ring's width: a dark line, then 2 px of copper

def curve(x1, y1, x2, y2):
    """A CSS cubic-bezier easing."""
    c = QEasingCurve(QEasingCurve.BezierSpline)
    c.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1, 1))
    return c

EASE = curve(.23, 1, .32, 1)  # quick out, long settle

def animation(parent, ms, step, ease=EASE):
    a = QVariantAnimation(parent, startValue=0.0, endValue=1.0, duration=ms, easingCurve=ease)
    a.valueChanged.connect(step)
    return a

def mono():
    """Consolas in spaced capitals, the bar's readout type."""
    f = QFont("Consolas")
    f.setPointSizeF(8)
    f.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)
    f.setCapitalization(QFont.AllUppercase)
    return f

def tag(text, name):
    """A label in the readout type; style.qss gives #heading and #label their family, size and colour."""
    label = QLabel(text, objectName=name)
    label.setFont(mono())
    return label

def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return QColor.fromRgbF(*(x + (y - x) * t for x, y in zip(a.getRgbF(), b.getRgbF())))

def rounded(rect, radius):
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path

def copper(rect):
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    for at, c in COPPER: g.setColorAt(at, QColor(c))
    return g

def sink(rect, depth, alpha=150):
    """The shadow along the top of anything set below the surface: glass, holes, keycaps."""
    g = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + depth))
    g.setColorAt(0, QColor(0, 0, 0, alpha))
    g.setColorAt(1, QColor(0, 0, 0, 0))
    return g

def glow(p, at, text, color, alpha=60):
    """Lit text as the bar draws it: a faint halo, then the figure."""
    p.setPen(QColor(color.red(), color.green(), color.blue(), alpha))
    for dx, dy in ((-.8, 0), (.8, 0), (0, -.8), (0, .8)): p.drawText(at + QPointF(dx, dy), text)
    p.setPen(color)
    p.drawText(at, text)

def keyboard_focus(w): return w.hasFocus() and w.window().testAttribute(Qt.WA_KeyboardFocusChange)

class Hover(QObject):
    """A control's hover light, the same for every control in Lilt: on at once when the pointer enters, and out over
    150 ms after it leaves. level is 0 to 1."""
    def __init__(self, widget):
        super().__init__(widget)
        self.level = 0.0
        self.out = animation(self, 150, lambda t: self.light(1 - t), QEasingCurve())
        widget.installEventFilter(self)
    def light(self, level):
        self.level = level
        self.parent().update()
    def eventFilter(self, widget, ev):
        if ev.type() == QEvent.Enter:
            self.out.stop()
            self.light(1.0)
        elif ev.type() == QEvent.Leave and self.level:
            self.out.start()
        return False

class Button(QPushButton):
    """A push button as style.qss draws it, whose hover light fades out over 150 ms when the pointer leaves instead of
    going out at once. It takes focus from Tab only, so clicking it leaves the caret where it was."""
    LIGHT = {"primary": 40}  # how much light laid over the face matches style.qss's hover; 12 for a plain button
    def __init__(self, text, name=""):
        super().__init__(text, objectName=name)
        self.setFocusPolicy(Qt.TabFocus)
        self.hover = Hover(self)
    def paintEvent(self, ev):
        super().paintEvent(ev)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fading = 0.0 if self.underMouse() or self.isDown() else self.hover.level  # under the pointer, style.qss lights it
        if self.objectName() == "ghost":  # style.qss leaves its label clear, so the label can fade with the light
            if fading: p.fillPath(rounded(QRectF(self.rect()), 8), QColor(255, 236, 200, int(15 * fading)))
            opt = QStyleOptionButton()
            self.initStyleOption(opt)
            p.setPen(mix(DIM, CREAM, 1.0 if self.underMouse() else self.hover.level))
            p.drawText(self.style().subElementRect(QStyle.SE_PushButtonContents, opt, self), Qt.AlignCenter, self.text())
        elif fading:
            p.setCompositionMode(QPainter.CompositionMode_Screen)
            light = self.LIGHT.get(self.objectName(), 12)
            p.fillPath(rounded(QRectF(self.rect()).adjusted(1, 1, -1, -1), 7), QColor(255, 236, 200, int(light * fading)))
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        if keyboard_focus(self):  # amber round the key; on the amber key, a dark ring just inside its edge
            primary = self.objectName() == "primary"
            inset = 2.75 if primary else .75
            ring = rounded(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset), 8 - inset)
            p.strokePath(ring, QPen(QColor("#2c1904") if primary else AMBER, 1.5))

def lamp(p, c, level, r=3.5, color=AMBER):
    """A panel lamp at c: dark glass at 0, a dull filament at .25, lit with a halo at 1, amber unless told otherwise."""
    dull = QColor("#5b5148")
    face = mix(QColor("#3b342d"), dull, level / .25) if level < .25 else mix(dull, color, (level - .25) / .75)
    heat = max(0.0, (level - .25) / .75) ** 2
    p.setPen(Qt.NoPen)
    if heat:
        halo = QRadialGradient(c, r * 3.2)
        halo.setColorAt(0, QColor(color.red(), color.green(), color.blue(), int(160 * heat)))
        halo.setColorAt(1, QColor(color.red(), color.green(), color.blue(), 0))
        p.setBrush(halo)
        p.drawEllipse(c, r * 3.2, r * 3.2)
    p.setBrush(QColor(0, 0, 0, 120))
    p.drawEllipse(c, r + 1, r + 1)
    p.setBrush(face)
    p.drawEllipse(c, r, r)
    p.setBrush(QColor(255, 255, 255, int(20 + 80 * heat)))
    p.drawEllipse(c + QPointF(-r * .3, -r * .35), r * .4, r * .4)

def filament(level, goal, dt):
    """A lamp's brightness dt seconds on: it comes on in 70 ms and cools over 600 ms."""
    return min(goal, level + dt / .07) if level < goal else max(goal, level - dt / .6)

def band(r, radius):
    """The copper band round r: 2 px of metal inside a dark line."""
    return rounded(r.adjusted(1, 1, -1, -1), radius - 1).subtracted(
        rounded(r.adjusted(EDGE, EDGE, -EDGE, -EDGE), radius - EDGE))

def glint(p, path, at, shine):
    """Light on the copper in path where the pointer is, as on a polished bezel."""
    g = QRadialGradient(QPointF(0, 0), 150)
    g.setColorAt(0, QColor(255, 228, 200, int(242 * shine)))
    g.setColorAt(.7, QColor(255, 228, 200, 0))
    brush = QBrush(g)
    brush.setTransform(QTransform().translate(at.x(), at.y()).scale(1, .6))
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setCompositionMode(QPainter.CompositionMode_Screen)
    p.fillPath(path, brush)
    p.restore()

def well(p, r, top, bottom, radius=6):
    """Glass set into the panel: a light lip below it, its face shaded from top to bottom, and a shadow along its top.
    Returns the face, to clip what shows on it."""
    p.fillPath(rounded(r, radius), QColor(255, 236, 200, 18))
    face = rounded(r.adjusted(0, 0, 0, -1), radius)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor(top))
    g.setColorAt(1, QColor(bottom))
    p.fillPath(face, g)
    p.fillPath(face, sink(r, 5, 230))
    return face

def rim(p, r, radius=6):
    """The black edge round a well's glass."""
    p.strokePath(rounded(r.adjusted(.5, .5, -.5, -1.5), radius - .5), QPen(QColor(0, 0, 0), 1))

def cap(p, r):
    """A keycap sunk into the panel, with a light lip below it."""
    face = rounded(r, 4)
    p.fillPath(face.translated(0, 1), QColor(255, 236, 200, 18))
    p.fillPath(face, QColor("#120d07"))
    p.fillPath(face, sink(r, 4, 255))
    p.strokePath(face, QPen(QColor(0, 0, 0), 1))

_tiles = {}
def tile(kind):
    """Tileable grey noise: "grain" is fine speckle; "brushed" is smeared along each row, like brushed metal."""
    if kind not in _tiles:
        w, h, smear = (128, 128, 1) if kind == "grain" else (512, 128, 96)
        rnd, data = random.Random(7), bytearray()
        for _ in range(h):
            row = [rnd.random() for _ in range(w)]
            if smear > 1:  # a box blur that wraps round the row, so the tile repeats without a seam
                wrap, acc, out = row + row[:smear], sum(row[:smear]), []
                for x in range(w):
                    out.append(acc / smear)
                    acc += wrap[x + smear] - wrap[x]
                row = [.5 + (v - .5) * math.sqrt(smear) * .6 for v in out]
            data += bytes(max(0, min(255, int(v * 255))) for v in row)
        _tiles[kind] = QImage(bytes(data), w, h, w, QImage.Format_Grayscale8).copy()
    return _tiles[kind]

def texture(p, path, kind, opacity):
    """Lays a noise tile over what is painted in path, one texel to a device pixel."""
    dpr = p.device().devicePixelRatioF()
    brush = QBrush(tile(kind))
    brush.setTransform(QTransform.fromScale(1 / dpr, 1 / dpr))
    p.save()
    p.setCompositionMode(QPainter.CompositionMode_Overlay)
    p.setOpacity(opacity)
    p.fillPath(path, brush)
    p.restore()

def metal(p, path, r):
    """The bar's warm metal in path: a dark gradient down r, brushed grain and a fine speckle."""
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    for at, c in ((0, "#2b2621"), (.38, "#1f1b17"), (1, "#151210")): g.setColorAt(at, QColor(c))
    p.fillPath(path, g)
    texture(p, path, "brushed", .2)
    texture(p, path, "grain", .09)

_lines = {}
def glaze(p, path, r):
    """The glass over a display in path: a dark scanline every third device pixel, and a sheen from the top left."""
    dpr = p.device().devicePixelRatioF()
    if dpr not in _lines:
        img = QImage(1, 3, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        img.setPixelColor(0, 0, QColor(0, 0, 0, 41))
        _lines[dpr] = QBrush(img)
        _lines[dpr].setTransform(QTransform.fromScale(1 / dpr, 1 / dpr))
    p.fillPath(path, _lines[dpr])
    a = math.radians(160)  # the CSS angle of the sheen: down and a little to the right
    d = QPointF(math.sin(a), -math.cos(a))
    half = (abs(r.width() * d.x()) + abs(r.height() * d.y())) / 2
    sheen = QLinearGradient(r.center() - d * half, r.center() + d * half)
    sheen.setColorAt(0, QColor(255, 240, 220, 15))
    sheen.setColorAt(.32, QColor(255, 240, 220, 0))
    p.fillPath(path, sheen)

WARMUP = ((0, 1.0), (.16, .1), (.28, .55), (.46, 0.0), (1, 0.0))  # a valve set's glass warming up: dark, a flicker, clear

def canvas(widget):
    """A transparent image the size of widget at its device pixel ratio, and a painter on it."""
    dpr = widget.devicePixelRatioF()
    img = QImage(widget.size() * dpr, QImage.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    return img, p

_traces = {}
def trace(path, n=72):
    """How loud a take was at n points along it, 0 to 1 and square-rooted so quiet speech still shows, read from its
    saved audio. None while the audio is missing or still being written."""
    key = str(path)
    if key not in _traces:
        try:
            with wave.open(key) as w:
                frames, rms = w.getnframes(), []
                step = max(1, frames // n)
                for i in range(n):  # 50 ms from the start of each stretch is enough, even for a 15-minute window
                    w.setpos(min(i * step, max(0, frames - 1)))
                    s = array.array("h", w.readframes(min(step, 800)))
                    rms.append(math.sqrt(math.sumprod(s, s) / len(s)) if s else 0.0)
        except (OSError, EOFError, wave.Error):
            return None
        top = max(rms, default=0) or 1
        _traces[key] = [math.sqrt(v / top) for v in rms]
    return _traces[key]

class Lamps(QObject):
    """How bright each lamp in a window is. A lamp comes on in 70 ms and cools over 600 ms, like the bar's filament."""
    def __init__(self, parent):
        super().__init__(parent)
        self.now, self.goal, self.owner, self.at = {}, {}, {}, 0.0
        self.clock = QTimer(self, interval=16)
        self.clock.timeout.connect(self.tick)
    def __call__(self, key): return self.now.get(key, 0.0)
    def set(self, key, goal, owner):
        self.goal[key], self.owner[key] = goal, owner
        if not owner.isVisible():
            self.now[key] = goal
        elif self.now.get(key, 0.0) != goal and not self.clock.isActive():
            self.at = time.monotonic()
            self.clock.start()
        owner.update()
    def tick(self):
        now = time.monotonic()
        dt, self.at, dirty = now - self.at, now, set()
        for key, goal in self.goal.items():
            v = self.now.get(key, 0.0)
            if v == goal: continue
            self.now[key] = filament(v, goal, dt)
            dirty.add(self.owner[key])
        for w in dirty: w.update()
        if not dirty: self.clock.stop()

class Ring(QWidget):
    """A glass well in a copper ring, holding child. While the pointer is over it, a glint follows the pointer round
    the ring."""
    def __init__(self, radius, well, child):
        super().__init__()
        self.radius, self.well, self.cache, self.overlay = radius, well, None, None  # well(p, rect, radius) paints the glass
        self.at, self.shine, self.inside = QPointF(), 0.0, False
        self.clock = QTimer(self, interval=16)
        self.clock.timeout.connect(self.follow)
        box = QVBoxLayout(self)
        box.setContentsMargins(EDGE, EDGE, EDGE, EDGE)
        box.addWidget(child)
    def pixmap(self):
        key = (self.size(), self.devicePixelRatioF())
        if not self.cache or self.cache[0] != key:
            img, p = canvas(self)
            r = QRectF(self.rect())
            p.fillPath(rounded(r, self.radius), QColor(0, 0, 0, 230))
            p.fillPath(band(r, self.radius), copper(r))
            self.well(p, r.adjusted(EDGE, EDGE, -EDGE, -EDGE), self.radius - EDGE)
            p.end()
            self.cache = (key, QPixmap.fromImage(img))
        return self.cache[1]
    def resizeEvent(self, ev):
        if self.overlay: self.overlay.setGeometry(self.rect().adjusted(EDGE, EDGE, -EDGE, -EDGE))
    def enterEvent(self, ev):
        self.inside = True
        self.clock.start()
    def leaveEvent(self, ev):
        self.inside = False  # follow() fades the glint out, then stops
    def follow(self):
        at = QPointF(self.mapFromGlobal(QCursor.pos()))
        shine = min(1.0, self.shine + .07) if self.inside else max(0.0, self.shine - .07)  # about 240 ms either way
        if at != self.at or shine != self.shine:
            self.at, self.shine = at, shine
            self.update(QRegion(self.rect()) - QRegion(self.rect().adjusted(EDGE, EDGE, -EDGE, -EDGE)))
        if not self.inside and not shine: self.clock.stop()
    def paintEvent(self, ev):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.pixmap())
        if self.shine: glint(p, band(QRectF(self.rect()), self.radius), self.at, self.shine)

def screen_well(p, r, radius):
    """The screen's glass: warm and dark, lit from the top left, sunk under its ring."""
    path = rounded(r, radius)
    g = QRadialGradient(QPointF(0, 0), 1)
    for at, c in ((0, "#1e170e"), (.55, "#120d08"), (1, "#0a0705")): g.setColorAt(at, QColor(c))
    brush = QBrush(g)
    brush.setTransform(QTransform().translate(r.left() + r.width() * .25, r.top()).scale(r.width() * 1.4, r.height() * 1.1))
    p.fillPath(path, brush)
    texture(p, path, "grain", .09)
    p.fillPath(path, sink(r, 18, 200))
    p.strokePath(rounded(r.adjusted(.5, .5, -.5, -.5), radius - .5), QPen(QColor(0, 0, 0, 215), 1))

def dial_well(p, r, radius):
    """The dial's glass: near black, sunk under its ring."""
    path = rounded(r, radius)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor("#0b0a09"))
    g.setColorAt(1, QColor("#100f0d"))
    p.fillPath(path, g)
    p.fillPath(path, sink(r, 14, 230))
    p.strokePath(rounded(r.adjusted(.5, .5, -.5, -.5), radius - .5), QPen(QColor(0, 0, 0, 205), 1))

class Body(QWidget):
    """A window painted as the bar's warm metal body: its gradient with brushed grain, a highlight along the top edge,
    and a soft shadow under each copper ring."""
    cache = None
    def paintEvent(self, ev):
        rings = [(QRect(r.mapTo(self, QPoint()), r.size()), r.radius) for r in self.findChildren(Ring)]
        key = (self.size(), self.devicePixelRatioF(), rings)
        if not self.cache or self.cache[0] != key:
            img, p = canvas(self)
            r = QRectF(self.rect())
            metal(p, rounded(r, 0), r)
            p.fillRect(QRectF(0, 0, r.width(), 1), QColor(255, 236, 200, 31))
            p.setPen(Qt.NoPen)
            for rect, radius in rings:
                for i in range(1, 7):
                    p.setBrush(QColor(0, 0, 0, 16))
                    p.drawRoundedRect(QRectF(rect).adjusted(7 - i, 8, i - 7, i + 3), radius + i, radius + i)
            p.end()
            self.cache = (key, QPixmap.fromImage(img))
        p = QPainter(self)
        p.drawPixmap(0, 0, self.cache[1])

class Glass(QWidget):
    """Over the screen: scanlines and a sheen, as on the bar's display, and a valve set's flicker as it warms up when
    the page changes."""
    def __init__(self, ring):
        super().__init__(ring)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.ring, self.veil = ring, 0.0
        self.warmup = animation(self, 380, self.dim, QEasingCurve())
        for at, v in WARMUP: self.warmup.setKeyValueAt(at, v)
        self.veil = 0.0  # setting the first key value reported it, which would hide the page until the first warm-up
        ring.overlay = self
        self.setGeometry(ring.rect().adjusted(EDGE, EDGE, -EDGE, -EDGE))
        self.raise_()
    def warm(self):
        if self.isVisible(): self.warmup.start()
    def dim(self, v):
        self.veil = v
        self.update()
    def paintEvent(self, ev):
        p = QPainter(self)
        if self.veil:
            p.setOpacity(self.veil)
            p.drawPixmap(-EDGE, -EDGE, self.ring.pixmap())
            p.setOpacity(1)
        r = QRectF(self.rect())
        glass = rounded(r, self.ring.radius - EDGE)
        for key in self.ring.findChildren(Button):  # the keys sit on the glass, not behind it
            if key.isVisible():
                glass = glass.subtracted(rounded(QRectF(QRect(self.mapFrom(self.ring, key.mapTo(self.ring, QPoint())), key.size())), 8))
        p.setRenderHint(QPainter.Antialiasing)
        glaze(p, glass, r)

class Grille(QWidget):
    """A speaker grille: holes on a 7 px pitch, as on a Braun radio's face."""
    def __init__(self):
        super().__init__()
        self.setFixedHeight(72)
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        face = rounded(r.adjusted(0, 0, 0, -1), 10)
        p.fillPath(rounded(r, 10), QColor(255, 236, 200, 18))
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor("#191613"))
        g.setColorAt(1, QColor("#13110e"))
        p.fillPath(face, g)
        p.fillPath(face, sink(r, 4, 215))
        p.setClipPath(face)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#060504"))
        cols, rows = int((r.width() - 6) // 7), int((r.height() - 7) // 7)
        x0, y0 = (r.width() - (cols - 1) * 7) / 2, (r.height() - 1 - (rows - 1) * 7) / 2
        for j in range(rows):
            for i in range(cols): p.drawEllipse(QPointF(x0 + 7 * i, y0 + 7 * j), 1.7, 1.7)

class Dial(QListWidget):
    """The takes as stations on a tuning scale: a long tick at each take, short ticks between, and a needle that swings
    to the take on show. A new take grows in at the top."""
    def __init__(self):
        super().__init__()
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_Hover)
        self.needle, self.grow = ROW / 2, 1.0
        self.hot, self.cold, self.cooling = -1, -1, 0.0  # the row under the pointer, and the row it just left
        self.swing = animation(self, 420, self.point, curve(.3, 1.4, .45, 1))
        self.growing = animation(self, 280, self.grown)
        self.letgo = animation(self, 150, self.cool, QEasingCurve())
        self.currentRowChanged.connect(self.aim)
    def growth(self, row): return self.grow if row == 0 else 1.0
    def hovered(self, row):
        """How lit a row is by the pointer: fully while under it, fading over 150 ms after it leaves, like every hover."""
        return 1.0 if row == self.hot else self.cooling if row == self.cold else 0.0
    def cool(self, t):
        self.cooling = 1 - t
        self.viewport().update()
    def viewportEvent(self, ev):
        if ev.type() in (QEvent.HoverEnter, QEvent.HoverMove, QEvent.HoverLeave):
            row = -1 if ev.type() == QEvent.HoverLeave else self.indexAt(ev.pos()).row()
            if row != self.hot:
                if self.hot >= 0:
                    self.cold = self.hot
                    self.letgo.start()
                self.hot = row
                self.viewport().update()
        return super().viewportEvent(ev)
    def aim(self, row):
        if row < 0: return
        self.swing.stop()
        if not self.isVisible(): return self.point(row * ROW + ROW / 2)
        self.swing.setStartValue(float(self.needle))
        self.swing.setEndValue(float(row * ROW + ROW / 2))
        self.swing.start()
    def point(self, y):
        self.needle = y
        self.viewport().update()
    def arrive(self):
        self.grown(0.0)
        self.growing.start()
    def grown(self, g):
        self.grow = g
        self.doItemsLayout()
    def paintEvent(self, ev):
        p = QPainter(self.viewport())
        self.paint_scale(p)
        p.end()
        super().paintEvent(ev)
        item = self.currentItem()
        if item and item.isSelected():
            p = QPainter(self.viewport())
            self.paint_needle(p)
            p.end()
    def paint_scale(self, p):
        top = self.verticalOffset()
        height = min(self.viewport().height(), (self.count() - 1 + self.grow) * ROW - top) if self.count() else 0
        if height <= 0: return
        p.fillRect(QRectF(12, 0, 1, height), QColor(255, 236, 200, 36))
        for k in range(max(0, (top - 5) // 10), (top + int(height)) // 10 + 1):
            if 5 + 10 * k - top < height: p.fillRect(QRect(9, 5 + 10 * k - top, 7, 1), QColor(255, 236, 200, 41))
        for k in range(top // ROW, (top + int(height)) // ROW + 1):
            if k * ROW + ROW // 2 - top < height: p.fillRect(QRect(6, k * ROW + ROW // 2 - top, 13, 1), QColor(255, 236, 200, 107))
    def paint_needle(self, p):
        y = self.needle - self.verticalOffset()
        p.setRenderHint(QPainter.Antialiasing)
        for width, alpha in ((12, 28), (7, 60), (4, 120)):
            p.setPen(QPen(QColor(255, 181, 74, alpha), width, cap=Qt.RoundCap))
            p.drawLine(QPointF(4, y), QPointF(26, y))
        p.setPen(QPen(LIT, 2, cap=Qt.RoundCap))
        p.drawLine(QPointF(4, y), QPointF(26, y))

class Readout(QWidget):
    """The take's facts as lit figures on the bar's display: how it went in and where the wait went. A new take's
    figures scramble, then lock, the way a display settles."""
    def __init__(self):
        super().__init__()
        self.items, self.done, self.mono = [], 1.0, mono()
        self.setFixedHeight(18)
        self.decoding = animation(self, 460, self.settle, QEasingCurve())
    def set_items(self, items):
        self.decoding.stop()
        self.items, self.done = items, 1.0
        self.update()
    def decode(self): self.decoding.start()
    def settle(self, v):
        self.done = v
        self.update()
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setFont(self.mono)
        fm = QFontMetricsF(self.mono)
        x, y = 0.0, (self.height() + fm.ascent() - fm.descent()) / 2
        for j, (label, value) in enumerate(self.items):
            if x + fm.horizontalAdvance(f"{label} {value}".strip()) > self.width(): break  # drop what won't fit whole
            p.setPen(LABEL)
            p.drawText(QPointF(x, y), label)
            x += fm.horizontalAdvance(label)
            if value:
                x += fm.horizontalAdvance(" ")
                lock = self.done * (len(value) + 3) - j
                shown = "".join(c if i < lock or not c.isdigit() else str(random.randrange(10)) for i, c in enumerate(value))
                glow(p, QPointF(x, y), shown, LIT)
                x += fm.horizontalAdvance(value)
            x += 18

class Scope(QWidget):
    """The take's voice on the bar's scope: how loud it was along the take. A new take is swept in by the beam."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(132, 32)
        self.levels, self.reveal = None, 1.0
        self.sweeping = animation(self, 760, self.swept, QEasingCurve())
    def set_trace(self, levels):
        self.sweeping.stop()
        self.levels, self.reveal = levels, 1.0
        self.update()
    def sweep(self): self.sweeping.start()
    def swept(self, v):
        self.reveal = v
        self.update()
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        face = well(p, r, "#0d130b", "#070a05")
        p.save()
        p.setClipPath(face)
        p.setPen(QPen(QColor("#18261a"), 1))
        for x in range(11, 132, 11): p.drawLine(QPointF(x + .5, 0), QPointF(x + .5, 31))
        p.drawLine(QPointF(0, 15.5), QPointF(132, 15.5))
        end, path = self.reveal * 134 - 2, QPainterPath()
        if self.levels:
            for i, a in enumerate(self.levels):
                x, h = 3 + i * 126 / (len(self.levels) - 1), max(.6, a * 13)
                if x > end: break
                path.moveTo(x, 15.5 - h)
                path.lineTo(x, 15.5 + h)
        else:  # no audio to draw: a flat line, no signal
            path.moveTo(3, 15.5)
            path.lineTo(max(3, min(129, end)), 15.5)
        p.setPen(QPen(QColor(168, 255, 96, 55), 3, cap=Qt.RoundCap))
        p.drawPath(path)
        p.setPen(QPen(GREEN, 1.1, cap=Qt.RoundCap))
        p.drawPath(path)
        if self.reveal < 1:
            p.setPen(QPen(QColor(168, 255, 96, 90), 6))
            p.drawLine(QPointF(end, 0), QPointF(end, 31))
            p.setPen(QPen(QColor("#d8ffb0"), 2))
            p.drawLine(QPointF(end, 0), QPointF(end, 31))
        p.restore()
        rim(p, r)

class Nav(QAbstractButton):
    """A panel key with a lamp that is lit while its page is open."""
    def __init__(self, text, lamps):
        super().__init__()
        self.setText(text)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setFixedHeight(36)
        self.lamps, self.mono, self.hover = lamps, mono(), Hover(self)
        self.toggled.connect(lambda on: lamps.set(self, float(on), self))
    def sizeHint(self): return QSize(160, 36)
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hover, down = self.hover.level, self.isDown()
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -1.5)
        face = rounded(r, 8)
        p.fillPath(face.translated(0, 1), QColor(0, 0, 0, 128))
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        if down: top, bottom = QColor("#1a1713"), QColor("#211d19")
        else: top, bottom = mix(QColor("#221e1a"), QColor("#26221d"), hover), mix(QColor("#1a1713"), QColor("#1c1915"), hover)
        g.setColorAt(0, top)
        g.setColorAt(1, bottom)
        p.fillPath(face, g)
        p.strokePath(face, QPen(QColor("#0e0c09"), 1))
        if not down: p.fillRect(QRectF(r.left() + 8, r.top() + .5, r.width() - 16, 1), QColor(255, 236, 200, 20))
        lamp(p, QPointF(r.left() + 14, r.center().y()), max(self.lamps(self), .25 * hover))
        p.setFont(self.mono)
        fm = QFontMetricsF(self.mono)
        at = QPointF(r.left() + 28, r.center().y() + (fm.ascent() - fm.descent()) / 2 + (1 if down else 0))
        if self.isChecked(): glow(p, at, self.text(), LIT, 50)
        else:
            p.setPen(mix(MUTED, HOVER, hover))
            p.drawText(at, self.text())
        if keyboard_focus(self): p.strokePath(rounded(r.adjusted(1, 1, -1, -1), 7), QPen(AMBER, 1.5))

class Rocker(QCheckBox):
    """A check box drawn as a small rocker with a lamp that is lit while it is on."""
    def __init__(self, text, lamps, **kw):
        super().__init__(text, **kw)
        self.lamps, self.hover = lamps, Hover(self)
        self.setFocusPolicy(Qt.TabFocus)
        self.toggled.connect(lambda on: lamps.set(self, float(on), self))
        lamps.set(self, float(self.isChecked()), self)
    def sizeHint(self): return QSize(math.ceil(44 + QFontMetricsF(self.font()).horizontalAdvance(self.text())), 22)
    def minimumSizeHint(self): return self.sizeHint()
    def hitButton(self, pos): return self.rect().contains(pos)
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(.5, (self.height() - 18) / 2 + .5, 31, 17)
        face = rounded(box, 5)
        raised = 1.0 if self.isChecked() else self.hover.level
        g = QLinearGradient(box.topLeft(), box.bottomLeft())
        g.setColorAt(0, mix(QColor("#24201b"), QColor("#2a251f"), raised))
        g.setColorAt(1, mix(QColor("#1a1713"), QColor("#1d1a16"), raised))
        p.fillPath(face.translated(0, 1), QColor(0, 0, 0, 120))
        p.fillPath(face, g)
        p.strokePath(face, QPen(QColor("#0b0907"), 1))
        p.fillRect(QRectF(box.left() + 5, box.top() + .5, box.width() - 10, 1), QColor(255, 236, 200, 20))
        lamp(p, box.center(), self.lamps(self), 3)
        if keyboard_focus(self): p.strokePath(rounded(box.adjusted(-2, -2, 2, 2), 7), QPen(AMBER, 1.5))
        p.setPen(CREAM if self.isEnabled() else MUTED)
        p.drawText(QRectF(42, 0, self.width() - 42, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())

class Fader(QWidget):
    """A percentage from 10 to 100 as a row of lamps: drag, click, scroll or use the arrow keys."""
    valueChanged = pyqtSignal(int)
    COUNT = 18
    def __init__(self, value, lamps):
        super().__init__()
        self.value, self.lamps, self.mono = value, lamps, mono()
        self.setFocusPolicy(Qt.StrongFocus)
        self.track = QRectF(.5, 2.5, self.COUNT * 8 + 6 - 1, 17)
        self.setFixedSize(math.ceil(self.track.right() + 12 + QFontMetricsF(self.mono).horizontalAdvance("100%")) + 2, 22)
        self.light()
    def light(self):
        lit = max(1, round(self.value / 100 * self.COUNT))
        for i in range(self.COUNT): self.lamps.set((self, i), float(i < lit), self)
    def setValue(self, value):
        value = max(10, min(100, int(round(value))))
        if value == self.value: return
        self.value = value
        self.light()
        self.valueChanged.emit(value)
    def slide(self, x): self.setValue(10 + max(0.0, min(1.0, (x - self.track.left() - 4) / (self.COUNT * 8 - 2))) * 90)
    def mousePressEvent(self, ev): self.slide(ev.pos().x())
    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.LeftButton: self.slide(ev.pos().x())
    def wheelEvent(self, ev): self.setValue(self.value + (5 if ev.angleDelta().y() > 0 else -5))
    def keyPressEvent(self, ev):
        step = {Qt.Key_Right: 5, Qt.Key_Up: 5, Qt.Key_Left: -5, Qt.Key_Down: -5}.get(ev.key())
        if step: self.setValue(self.value + step)
        else: super().keyPressEvent(ev)
    def changeEvent(self, ev):
        if ev.type() == ev.EnabledChange: self.update()
        super().changeEvent(ev)
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t, on = self.track, self.isEnabled()
        face = rounded(t, 5)
        p.fillPath(face.translated(0, 1), QColor(255, 236, 200, 15))
        p.fillPath(face, QColor("#0d0a07"))
        p.fillPath(face, sink(t, 4, 255))
        p.setPen(Qt.NoPen)
        for i in range(self.COUNT):
            v, r = self.lamps((self, i)), QRectF(t.left() + 4.5 + i * 8, t.center().y() - 5, 6, 10)
            if on and v > .3:
                p.setBrush(QColor(255, 181, 74, int(70 * v * v)))
                p.drawRoundedRect(r.adjusted(-1.5, -1.5, 1.5, 1.5), 3, 3)
            p.setBrush(mix(QColor("#2a231c"), AMBER if on else QColor("#5a4a34"), v))
            p.drawRoundedRect(r, 1.5, 1.5)
        p.setFont(self.mono)
        fm = QFontMetricsF(self.mono)
        at = QPointF(t.right() + 12, (self.height() + fm.ascent() - fm.descent()) / 2)
        if on: glow(p, at, f"{self.value}%", LIT)
        else:
            p.setPen(QColor("#8a7a62"))
            p.drawText(at, f"{self.value}%")
        if keyboard_focus(self): p.strokePath(rounded(t.adjusted(-2, -2, 2, 2), 7), QPen(AMBER, 1.5))

class Keys(QWidget):
    """The shortcuts: words in the window's type, keys as lit caps like the bar's tags. The parts of a row's keys in
    [brackets] are caps."""
    LINE = 30
    def __init__(self, rows):
        super().__init__()
        self.rows, self.mono = [(re.split(r"\[(.+?)\]", keys), what) for keys, what in rows], mono()
    def lay(self, parts):
        """Where each part of a row's keys goes, as (x, width, is a cap, text), and where the row ends."""
        fw, fm = QFontMetricsF(self.font()), QFontMetricsF(self.mono)
        x, out = 0.0, []
        for i, part in enumerate(parts):
            if not part: continue
            cap = i % 2 == 1
            if cap and out: x += 2
            w = fm.horizontalAdvance(part) + 12 if cap else fw.horizontalAdvance(part)
            out.append((x, w, cap, part))
            x += w + (2 if cap else 0)
        return out, x
    def column(self): return max(self.lay(parts)[1] for parts, _ in self.rows) + 24
    def sizeHint(self):
        fw = QFontMetricsF(self.font())
        return QSize(math.ceil(self.column() + max(fw.horizontalAdvance(w) for _, w in self.rows)), self.LINE * len(self.rows) - 10)
    def minimumSizeHint(self): return self.sizeHint()
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fw, fm, col = QFontMetricsF(self.font()), QFontMetricsF(self.mono), self.column()
        for row, (parts, what) in enumerate(self.rows):
            top = row * self.LINE
            for x, w, is_cap, part in self.lay(parts)[0]:
                if is_cap:
                    cap(p, QRectF(x + .5, top + .5, w - 1, 19))
                    p.setFont(self.mono)
                    glow(p, QPointF(x + 6, top + (20 + fm.ascent() - fm.descent()) / 2), part, LIT, 45)
                else:
                    p.setFont(self.font())
                    p.setPen(CREAM)
                    p.drawText(QPointF(x, top + (20 + fw.ascent() - fw.descent()) / 2), part)
            p.setFont(self.font())
            p.setPen(DIM)
            p.drawText(QPointF(col, top + (20 + fw.ascent() - fw.descent()) / 2), what)

class Swap(QObject):
    """Changes a button's label for a moment, blurring between the two like a display changing."""
    def __init__(self, button, done):
        super().__init__(button)
        self.button, self.labels, self.showing = button, (button.text(), done), 0
        button.ensurePolished()
        widths = []
        for text in self.labels:  # as wide as the longer label, so nothing beside it moves
            button.setText(text)
            widths.append(button.sizeHint().width())
        button.setText(self.labels[0])
        button.setMinimumWidth(max(widths))
        self.change = animation(self, 300, self.step, QEasingCurve())
        self.change.finished.connect(lambda: button.setGraphicsEffect(None))
        self.back = QTimer(self, singleShot=True, interval=1300)
        self.back.timeout.connect(lambda: self.flip(0))
    def fire(self):
        self.back.start()
        self.flip(1)
    def flip(self, i):
        if self.showing == i: return
        self.showing = i
        if not self.button.graphicsEffect(): self.button.setGraphicsEffect(QGraphicsBlurEffect(blurRadius=0))
        self.change.start()
    def step(self, t):
        effect = self.button.graphicsEffect()
        if effect: effect.setBlurRadius(5 * math.sin(math.pi * t))
        if t >= .5: self.button.setText(self.labels[self.showing])

class Heat(QObject):
    """A new take's text arrives filament-hot and cools to its resting colour over a second."""
    def __init__(self, box):
        super().__init__(box)
        self.box = box
        self.cooling = animation(self, 1100, lambda t: self.tint(mix(LIT, CREAM, t)))
        self.cooling.finished.connect(lambda: self.tint(None))
    def start(self): self.cooling.start()
    def stop(self):
        if self.cooling.state() == QVariantAnimation.Running:
            self.cooling.stop()
            self.tint(None)
    def tint(self, color):
        doc = self.box.document()
        doc.setUndoRedoEnabled(False)
        cur = QTextCursor(doc)
        cur.select(QTextCursor.Document)
        f = QTextCharFormat()
        if color: f.setForeground(color)
        cur.setCharFormat(f)
        doc.setUndoRedoEnabled(True)
