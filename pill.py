"""The pill: a small field-radio faceplate with a lamp, an oscilloscope and an amber VFD readout."""
import math
from PyQt5.QtWidgets import QWidget, QApplication
from PyQt5.QtCore import Qt, QTimer, QRectF, QPointF, QPoint, pyqtSignal
from PyQt5.QtGui import (QPainter, QColor, QPen, QFont, QFontMetrics, QLinearGradient,
                         QRadialGradient, QPainterPath)

AMBER, AMBER_DIM, GREEN, RED = QColor("#ffb54a"), QColor("#7a5420"), QColor("#a8ff60"), QColor("#ff5a36")
IDLE, FULL, M = (120, 12), (468, 62), 10
LAMPS = {"live": RED, "busy": AMBER, "done": GREEN, "error": RED, "note": AMBER}

def lerp(a, b, t): return a + (b - a) * t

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
        self.anchor = None
        self.drag = None
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)

    # ---- state -------------------------------------------------------------
    def show_state(self, state, status="", text=""):
        self.state, self.status, self.text = state, status, text
        self.goal = 0.0 if state == "idle" else 1.0
        if state == "idle": self.samples, self.level = [], 0.0
        if not self.clock.isActive(): self.clock.start(16)
        self.place()
        self.update()

    def place(self):
        if self.anchor is None:
            area = QApplication.primaryScreen().availableGeometry()
            self.anchor = QPoint(area.center().x(), area.bottom() - 34)
        w, h = lerp(IDLE[0], FULL[0], self.e), lerp(IDLE[1], FULL[1], self.e)
        self.setGeometry(int(self.anchor.x() - w / 2 - M), int(self.anchor.y() - h - M), int(w + 2 * M), int(h + 2 * M))
        resting = self.state == "idle" and self.e < .01
        self.setWindowOpacity(1.0 if self.hover or not resting else self.idle_opacity)
        visible = not resting or self.show_idle or self.always  # always-on is never hidden: it is listening
        if visible and not self.isVisible(): self.show()
        elif not visible and self.isVisible(): self.hide()

    def tick(self):
        self.phase += .09
        self.level *= .9
        step = self.goal - self.e
        self.e = self.goal if abs(step) < .01 else self.e + step * .22
        self.place()
        self.update()
        if self.state == "idle" and self.e == 0: self.clock.stop()

    def feed(self, samples, level):
        self.samples, self.level = samples, max(self.level, level)

    # ---- input -------------------------------------------------------------
    def scr_rect(self):
        r = self.body()
        return QRectF(r.right() - 66, r.top() + 33, 52, 17)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.RightButton:
            self.menu.emit(ev.globalPos())
        elif self.e > .9 and self.scr_rect().contains(QPointF(ev.pos())):
            self.toggleScreen.emit()
        else:
            self.drag = ev.globalPos() - self.anchor

    def mouseMoveEvent(self, ev):
        if self.drag is not None and ev.buttons() & Qt.LeftButton:
            self.anchor = ev.globalPos() - self.drag
            self.place()

    def mouseReleaseEvent(self, ev):
        if self.drag is not None: self.moved.emit(self.anchor)
        self.drag = None

    def mouseDoubleClickEvent(self, ev):
        self.openLog.emit()

    def enterEvent(self, ev):
        self.hover = True
        self.setToolTip("Always on · Right Alt pastes the last 15 minutes · Ctrl+Alt+\\ stops" if self.always else
                        "Hold Right Alt to talk · double-tap to lock · double-click for log")
        self.place()

    def leaveEvent(self, ev):
        self.hover = False
        self.place()

    # ---- paint -------------------------------------------------------------
    def body(self):
        return QRectF(M, M, self.width() - 2 * M, self.height() - 2 * M)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.body()
        rad = r.height() / 2
        for i in range(1, 6):  # soft drop shadow
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 14))
            p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), rad + i, rad + i)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor("#3a342c"))
        g.setColorAt(.5, QColor("#211d18"))
        g.setColorAt(1, QColor("#151310"))
        p.setBrush(g)
        p.setPen(QPen(QColor("#5a5145"), 1))
        p.drawRoundedRect(r, rad, rad)
        p.setPen(QPen(QColor(255, 236, 200, 34), 1))
        p.drawLine(QPointF(r.left() + rad, r.top() + 1.5), QPointF(r.right() - rad, r.top() + 1.5))
        content = max(0.0, (self.e - .55) / .45)
        if content < 1:
            p.setOpacity(1 - content)
            self.paint_idle(p, r)
        if content > 0:
            p.setOpacity(content)
            self.paint_full(p, r)

    def paint_idle(self, p, r):
        y = r.center().y()
        glow = RED if self.always else AMBER if self.hover else AMBER_DIM
        p.setPen(QPen(QColor(glow.red(), glow.green(), glow.blue(), 60), 4, cap=Qt.RoundCap))
        p.drawLine(QPointF(r.left() + 22, y), QPointF(r.right() - 14, y))
        p.setPen(QPen(glow, 1.2, cap=Qt.RoundCap))
        p.drawLine(QPointF(r.left() + 22, y), QPointF(r.right() - 14, y))
        p.setPen(Qt.NoPen)
        p.setBrush(RED if self.always else GREEN if self.screen_ctx else QColor("#6b6358"))
        p.drawEllipse(QPointF(r.left() + 11, y), 2.2, 2.2)

    def glass(self, p, rect, top, bottom):
        g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        g.setColorAt(0, QColor(top))
        g.setColorAt(1, QColor(bottom))
        p.setBrush(g)
        p.setPen(QPen(QColor("#0a0806"), 1.4))
        p.drawRoundedRect(rect, 6, 6)

    def paint_full(self, p, r):
        cy = r.center().y()
        lamp = LAMPS.get(self.state, AMBER)
        on = self.state != "busy" or math.sin(self.phase * 3) > -.2
        if self.state == "live": on = math.sin(self.phase * 1.6) > -.6
        c = QPointF(r.left() + 22, cy)
        if on:
            halo = QRadialGradient(c, 15)
            halo.setColorAt(0, QColor(lamp.red(), lamp.green(), lamp.blue(), 150))
            halo.setColorAt(1, QColor(lamp.red(), lamp.green(), lamp.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(c, 15, 15)
        p.setPen(QPen(QColor("#0a0806"), 1))
        p.setBrush(lamp if on else lamp.darker(320))
        p.drawEllipse(c, 5.5, 5.5)
        p.setBrush(QColor(255, 255, 255, 90 if on else 25))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(c.x() - 1.6, c.y() - 1.8), 1.6, 1.6)

        scope = QRectF(r.left() + 40, r.top() + 9, 98, r.height() - 18)
        self.glass(p, scope, "#0d130b", "#070a05")
        p.save()
        p.setClipRect(scope.adjusted(2, 2, -2, -2))
        p.setPen(QPen(QColor("#18261a"), 1))
        for i in range(1, 6):
            x = scope.left() + i * scope.width() / 6
            p.drawLine(QPointF(x, scope.top()), QPointF(x, scope.bottom()))
        p.drawLine(QPointF(scope.left(), scope.center().y()), QPointF(scope.right(), scope.center().y()))
        self.paint_trace(p, scope)
        p.restore()

        vfd = QRectF(scope.right() + 10, scope.top(), r.width() - 228, scope.height())
        self.glass(p, vfd, "#1c1207", "#0d0803")
        p.save()
        p.setClipRect(vfd.adjusted(3, 2, -3, -2))
        small = QFont("Consolas", 7)
        small.setBold(True)
        small.setLetterSpacing(QFont.AbsoluteSpacing, 1.2)
        big = QFont("Consolas", 10)
        self.vfd_text(p, QPointF(vfd.left() + 9, vfd.top() + 13), self.status.upper(), small, AMBER_DIM.lighter(170))
        line = " ".join(self.text.split()) or {"live": "listening…", "busy": "tuning…"}.get(self.state, "")
        room = int(vfd.width() - 18)
        shown = QFontMetrics(big).elidedText(line, Qt.ElideLeft if self.state in ("live", "busy") else Qt.ElideRight, room)
        self.vfd_text(p, QPointF(vfd.left() + 9, vfd.bottom() - 9), shown, big, AMBER if self.text else AMBER_DIM.lighter(140))
        p.setPen(QPen(QColor(0, 0, 0, 70), 1))
        for y in range(int(vfd.top()), int(vfd.bottom()), 2):
            p.drawLine(QPointF(vfd.left(), y), QPointF(vfd.right(), y))
        p.restore()

        tags = QFont("Consolas", 7)
        tags.setBold(True)
        tags.setLetterSpacing(QFont.AbsoluteSpacing, 1)
        x = r.right() - 66
        self.tag(p, QRectF(x, r.top() + 11, 52, 17), self.lock or self.app or "LILT", bool(self.lock), tags)
        self.tag(p, self.scr_rect(), "SCR", self.screen_ctx, tags)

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

    def vfd_text(self, p, at, text, font, color):
        p.setFont(font)
        p.setPen(QColor(color.red(), color.green(), color.blue(), 60))
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            p.drawText(at + QPointF(dx * .8, dy * .8), text)
        p.setPen(color)
        p.drawText(at, text)

    def tag(self, p, rect, text, lit, font):
        p.setPen(QPen(QColor("#0e0c09"), 1))
        p.setBrush(QColor("#1a1713"))
        p.drawRoundedRect(rect, 4, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(AMBER if lit else QColor("#4a433a"))
        p.drawEllipse(QPointF(rect.left() + 8, rect.center().y()), 2.3, 2.3)
        p.setFont(font)
        p.setPen(AMBER if lit else QColor("#8a8070"))
        p.drawText(rect.adjusted(14, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, text)
