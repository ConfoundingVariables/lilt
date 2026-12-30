"""The bar, finished like the log window: a lamp, an oscilloscope, a lit readout and two keycaps on warm brushed metal
inside a copper band. It rests as a thin line and opens while Lilt listens."""
import math, random, re, time
from PyQt5.QtWidgets import QWidget, QApplication
from PyQt5.QtCore import Qt, QTimer, QRectF, QPointF, QPoint, pyqtSignal
from PyQt5.QtGui import QPainter, QColor, QPen, QFont, QFontMetricsF, QPainterPath, QPixmap, QCursor
import console
from console import AMBER, LIT, LABEL, MUTED, HOVER, GREEN, EDGE, mix, rounded, glow

AMBER_DIM, RED, HOT = QColor("#7a5420"), QColor("#ff5a36"), QColor("#fff1dc")
IDLE, FULL, M = (120, 12), (468, 62), 10
LAMPS = {"live": RED, "busy": AMBER, "done": GREEN, "error": RED, "note": AMBER}
FIGURES = re.compile(r"(\d[\d:.]*S?)")  # the readout lights these, such as 00:07 and 1.8S; the words around them are labels
FADE = .15  # s: how long any hover light takes to go out

def lerp(a, b, t): return a + (b - a) * t

def consolas(points, bold=False, spacing=0.0):
    f = QFont("Consolas", points)
    f.setBold(bold)
    f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f

class Pill(QWidget):
    toggleScreen = pyqtSignal()
    openLog = pyqtSignal()
    menu = pyqtSignal(QPoint)
    moved = pyqtSignal(QPoint)

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.state, self.status, self.text = "idle", "", ""
        self.lock, self.app, self.screen_ctx = "", "", True
        self.samples, self.level, self.phase = [], 0.0, 0.0
        self.e, self.goal, self.hover = 0.0, 0.0, False
        self.idle_opacity, self.show_idle, self.always = 0.45, True, False
        self.anchor = self.drag = None
        self.dragged = False
        # Between frames: the lamp and its colour, the keycaps' lamps, the pointer and its light on the copper, the hover
        # light, the window's opacity; and when the state changed, words landed and the readout opened.
        self.lamp, self.hue, self.keys = 0.0, AMBER, [0.0, 0.0]
        self.at, self.shine, self.lift, self.key_lift = QPointF(), 0.0, 0.0, 0.0
        self.opacity, self.last = 0.0, time.monotonic()
        self.changed = self.landed = self.opened = -1.0
        self.cache = None
        self.small, self.big, self.tags = consolas(7, True, 1.2), consolas(10), consolas(7, True, 1)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)

    # ---- state -------------------------------------------------------------
    def show_state(self, state, status="", text=""):
        now = time.monotonic()
        if state != self.state:
            self.changed = now  # the busy lamp's breathing and the readout's decode count from here
            self.hue = LAMPS.get(state, self.hue)  # idle keeps the last colour, so the lamp cools in it
        if state == "done" and (state, text) != (self.state, self.text): self.landed = now  # the pasted words cool from here
        self.state, self.status, self.text = state, status, text
        self.goal = 0.0 if state == "idle" else 1.0
        if state == "idle": self.samples, self.level = [], 0.0
        self.run()
        self.place()
        self.update()

    def run(self):
        if not self.clock.isActive():
            self.last = time.monotonic()
            self.clock.start(16)

    def resting(self): return self.state == "idle" and self.e < .01

    def faded(self):
        """How opaque the bar should be: fully while it is open or under the pointer, else the idle opacity, or not at
        all while the idle bar is hidden."""
        if self.hover or not self.resting(): return 1.0
        return self.idle_opacity if self.show_idle or self.always else 0.0

    def place(self):
        if self.anchor is None:
            area = QApplication.primaryScreen().availableGeometry()
            self.anchor = QPoint(area.center().x(), area.bottom() - 34)
        w, h = lerp(IDLE[0], FULL[0], self.e), lerp(IDLE[1], FULL[1], self.e)
        self.setGeometry(int(self.anchor.x() - w / 2 - M), int(self.anchor.y() - h - M), int(w + 2 * M), int(h + 2 * M))
        goal = self.faded()
        if goal > self.opacity or not self.clock.isActive(): self.opacity = goal  # it lights at once; tick dims it
        self.setWindowOpacity(self.opacity)
        if self.opacity and not self.isVisible(): self.show()
        elif not self.opacity and self.isVisible(): self.hide()

    def lit(self, now):
        """How bright the lamp wants to be: dark at rest, breathing while busy, lit otherwise."""
        if self.state == "idle": return 0.0
        if self.state == "busy": return 1.0 if (now - self.changed) % .9 < .45 else 0.0
        return 1.0

    def tick(self):
        now = time.monotonic()
        dt, self.last = min(.05, now - self.last), now
        self.phase += .09
        self.level *= .9
        was, step = self.e, self.goal - self.e
        self.e = self.goal if abs(step) < .01 else self.e + step * .22
        if was <= .55 < self.e: self.opened = now  # the readout warms up like a valve set as the face comes through
        self.lamp = console.filament(self.lamp, self.lit(now), dt)
        self.keys = [console.filament(v, float(on), dt) for v, on in zip(self.keys, (bool(self.lock), self.screen_ctx))]
        self.shine = min(1.0, self.shine + dt / .24) if self.hover else max(0.0, self.shine - dt / .24)
        self.lift = 1.0 if self.hover else max(0.0, self.lift - dt / FADE)
        self.key_lift = 1.0 if self.hover and self.on_key(self.at) else max(0.0, self.key_lift - dt / FADE)
        goal = self.faded()
        if self.opacity > goal: self.opacity = max(goal, self.opacity - dt * (1 - goal) / FADE)
        self.place()
        self.update()
        if (self.state == "idle" and self.e == 0 and not self.lamp and self.opacity == self.faded()
                and self.shine == self.lift == float(self.hover)):
            self.clock.stop()

    def feed(self, samples, level):
        self.samples, self.level = samples, max(self.level, level)

    # ---- input -------------------------------------------------------------
    def scr_rect(self):
        r = self.body()
        return QRectF(r.right() - 66, r.top() + 33, 52, 17)

    def on_key(self, at): return self.e > .9 and self.scr_rect().contains(at)

    def point(self, at):
        self.setCursor(Qt.PointingHandCursor if self.on_key(at) else Qt.ArrowCursor)

    def keep_on_screen(self, at):
        """at as the bar's anchor, moved where the whole open bar fits on the screen under the pointer."""
        area = (QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()).availableGeometry()
        return QPoint(max(area.left() + FULL[0] // 2, min(area.right() - FULL[0] // 2, at.x())),
                      max(area.top() + FULL[1], min(area.bottom(), at.y())))

    def mousePressEvent(self, ev):
        if ev.button() == Qt.RightButton:
            self.menu.emit(ev.globalPos())
        elif self.on_key(QPointF(ev.pos())):
            self.toggleScreen.emit()
        else:
            self.drag, self.dragged = ev.globalPos() - self.anchor, False
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, ev):
        self.at = QPointF(ev.pos())
        if self.drag is not None and ev.buttons() & Qt.LeftButton:
            self.anchor, self.dragged = self.keep_on_screen(ev.globalPos() - self.drag), True
            self.place()
        else:
            self.point(self.at)
        if self.shine: self.update()  # the light on the copper follows the pointer

    def mouseReleaseEvent(self, ev):
        if self.dragged: self.moved.emit(self.anchor)
        self.drag, self.dragged = None, False
        self.point(QPointF(ev.pos()))

    def mouseDoubleClickEvent(self, ev):
        self.openLog.emit()

    def enterEvent(self, ev):
        self.hover, self.lift, self.at = True, 1.0, QPointF(self.mapFromGlobal(QCursor.pos()))
        self.setToolTip("Always on. Right Alt pastes the last 15 minutes, and Ctrl+Alt+\\ turns it off." if self.always else
                        "Hold Right Alt to talk, or double-tap it to keep listening. Double-click the bar for the log.")
        self.run()
        self.place()
        self.update()

    def leaveEvent(self, ev):
        self.hover = False
        self.run()  # the hover light and the light on the copper fade out

    # ---- paint -------------------------------------------------------------
    def body(self):
        return QRectF(M, M, self.width() - 2 * M, self.height() - 2 * M)

    def chassis(self):
        """The bar's body, kept while its size holds: a soft shadow, a dark edge, 2 px of copper, then brushed warm metal
        with a dark inner rim and a highlight along its top."""
        key = (self.size(), self.devicePixelRatioF())
        if not self.cache or self.cache[0] != key:
            img, p = console.canvas(self)
            r = self.body()
            rad = r.height() / 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 14))
            for i in range(1, 6): p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), rad + i, rad + i)
            p.fillPath(rounded(r, rad), QColor(0, 0, 0, 230))
            p.fillPath(console.band(r, rad), console.copper(r))
            inner, ir = r.adjusted(EDGE, EDGE, -EDGE, -EDGE), max(0.0, rad - EDGE)
            console.metal(p, rounded(inner, ir), inner)
            p.strokePath(rounded(inner.adjusted(.5, .5, -.5, -.5), max(0.0, ir - .5)), QPen(QColor(0, 0, 0, 214), 1))
            if inner.width() > 2 * ir + 4:
                p.fillRect(QRectF(inner.left() + ir, inner.top() + 1, inner.width() - 2 * ir, 1), QColor(255, 236, 200, 31))
            p.end()
            self.cache = (key, QPixmap.fromImage(img))
        return self.cache[1]

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, self.chassis())
        r = self.body()
        if self.shine: console.glint(p, console.band(r, r.height() / 2), self.at, self.shine)
        content = max(0.0, (self.e - .55) / .45)
        if content < 1:
            p.setOpacity(1 - content)
            self.paint_idle(p, r)
        if content > 0:
            p.setOpacity(content)
            self.paint_full(p, r)

    def paint_idle(self, p, r):
        y = r.center().y()
        line = RED if self.always else mix(AMBER_DIM, AMBER, self.lift)
        p.setPen(QPen(QColor(line.red(), line.green(), line.blue(), 60), 3, cap=Qt.RoundCap))
        p.drawLine(QPointF(r.left() + 20, y), QPointF(r.right() - 12, y))
        p.setPen(QPen(line, 1.2, cap=Qt.RoundCap))
        p.drawLine(QPointF(r.left() + 20, y), QPointF(r.right() - 12, y))
        on = self.always or self.screen_ctx  # green while screenshots go with each take
        console.lamp(p, QPointF(r.left() + 11, y), .8 if on else .25, 1.7, RED if self.always else GREEN)

    def paint_full(self, p, r):
        now, still = time.monotonic(), not self.clock.isActive()  # still: a render such as verify's, every animation done
        cy = r.center().y()
        console.lamp(p, QPointF(r.left() + 22, cy), float(self.state != "idle") if still else self.lamp, 5.5, self.hue)

        scope = QRectF(r.left() + 40, r.top() + 9, 98, r.height() - 18)
        face = console.well(p, scope, "#0d130b", "#070a05")
        p.save()
        p.setClipPath(face)
        p.setPen(QPen(QColor("#18261a"), 1))
        for i in range(1, 6):
            x = scope.left() + i * scope.width() / 6
            p.drawLine(QPointF(x, scope.top()), QPointF(x, scope.bottom()))
        p.drawLine(QPointF(scope.left(), scope.center().y()), QPointF(scope.right(), scope.center().y()))
        self.paint_trace(p, scope)
        p.restore()
        console.rim(p, scope)

        vfd = QRectF(scope.right() + 10, scope.top(), r.width() - 228, scope.height())
        face = console.well(p, vfd, "#1c1207", "#0d0803")
        p.save()
        p.setClipPath(face)
        self.readout(p, QPointF(vfd.left() + 9, vfd.top() + 13), 1.0 if still else (now - self.changed) / .46)
        line = " ".join(self.text.split()) or {"live": "listening…", "busy": "tuning…"}.get(self.state, "")
        cooled = 1.0 if still or self.state != "done" else (now - self.landed) / 1.1
        p.setFont(self.big)
        shown = QFontMetricsF(self.big).elidedText(line, Qt.ElideLeft if self.state in ("live", "busy") else Qt.ElideRight,
                                                  vfd.width() - 18)
        glow(p, QPointF(vfd.left() + 9, vfd.bottom() - 9), shown, mix(HOT, AMBER, cooled) if self.text else AMBER_DIM.lighter(140))
        console.glaze(p, face, vfd)
        veil = 0.0 if still else self.veil(now)
        if veil:  # the glass still dark from warming up
            p.setOpacity(p.opacity() * veil)
            console.well(p, vfd, "#1c1207", "#0d0803")
        p.restore()
        console.rim(p, vfd)

        x = r.right() - 66
        keys = [float(bool(self.lock)), float(self.screen_ctx)] if still else self.keys
        self.key(p, QRectF(x, r.top() + 11, 52, 17), self.lock or self.app or "LILT", keys[0], 0.0)
        self.key(p, self.scr_rect(), "SCR", keys[1], self.key_lift)

    def veil(self, now):
        """How dark the readout's glass still is as the bar opens, after console.WARMUP."""
        t = (now - self.opened) / .38
        for (a, va), (b, vb) in zip(console.WARMUP, console.WARMUP[1:]):
            if a <= t <= b: return va + (vb - va) * (t - a) / (b - a)
        return 0.0

    def readout(self, p, at, done):
        """The status as the window's readout: words in dim amber and figures lit. When the state changes the figures
        scramble, then lock from the left as done goes from 0 to 1."""
        p.setFont(self.small)
        fm = QFontMetricsF(self.small)
        text, x, i = self.status.upper(), at.x(), 0
        lock = min(1.0, done) * (len(text) + 3) - 3
        for part in filter(None, FIGURES.split(text)):
            shown = "".join(str(random.randrange(10)) if c.isdigit() and i + k >= lock else c for k, c in enumerate(part))
            if FIGURES.fullmatch(part): glow(p, QPointF(x, at.y()), shown, LIT)
            else:
                p.setPen(LABEL)
                p.drawText(QPointF(x, at.y()), shown)
            x += fm.horizontalAdvance(part)
            i += len(part)

    def key(self, p, r, text, lit, lift):
        """A tag as a keycap with a small lamp that is lit while the tag is on; lift is the pointer's hover light."""
        console.cap(p, r.adjusted(.5, .5, -.5, -.5))
        console.lamp(p, QPointF(r.left() + 9, r.center().y()), max(lit, .25 * lift), 2.2)
        p.setFont(self.tags)
        fm = QFontMetricsF(self.tags)
        at = QPointF(r.left() + 16, r.center().y() + (fm.ascent() - fm.descent()) / 2)
        if lit > .5: glow(p, at, text, LIT, 45)
        else:
            p.setPen(mix(MUTED, HOVER, lift))
            p.drawText(at, text)

    def paint_trace(self, p, box):
        mid, half = box.center().y(), box.height() / 2 - 4
        path = QPainterPath()
        color = AMBER
        if self.state == "live" and self.samples:
            n = len(self.samples)
            gain = 1.0 / max(.08, max(abs(s) for s in self.samples)) * min(1, .25 + self.level)
            for i, s in enumerate(self.samples):
                pt = QPointF(box.left() + box.width() * i / (n - 1), mid - max(-1, min(1, s * gain)) * half)
                path.lineTo(pt) if i else path.moveTo(pt)
        elif self.state == "busy":
            for i in range(60):  # a tuning dial sweeping for the station
                x = box.left() + box.width() * i / 59
                p.setPen(QPen(QColor("#3c5a2c"), 1))
                p.drawLine(QPointF(x, box.bottom() - (7 if i % 5 == 0 else 4)), QPointF(x, box.bottom()))
            nx = box.center().x() + math.sin(self.phase * 1.4) * box.width() * .42
            p.setPen(QPen(QColor(255, 90, 54, 90), 4))
            p.drawLine(QPointF(nx, box.top()), QPointF(nx, box.bottom()))
            p.setPen(QPen(RED, 1.3))
            p.drawLine(QPointF(nx, box.top()), QPointF(nx, box.bottom()))
            return
        else:
            color = {"done": GREEN, "error": RED}.get(self.state, AMBER)
            for i in range(80):
                x = i / 79
                y = math.sin(x * 18 + self.phase * 2) * (.12 if self.state == "done" else .03)
                pt = QPointF(box.left() + box.width() * x, mid - y * half)
                path.lineTo(pt) if i else path.moveTo(pt)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 55), 4))
        p.drawPath(path)
        p.setPen(QPen(color, 1.3))
        p.drawPath(path)
