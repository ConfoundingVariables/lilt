import sys, os, math, time, array, threading
from ctypes import wintypes
from pathlib import Path
from PyQt5.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QListWidget,
    QListWidgetItem, QPlainTextEdit, QCheckBox, QSlider, QMenu, QAction, QSystemTrayIcon)
from PyQt5.QtCore import Qt, QTimer, QObject, pyqtSignal, QAbstractNativeEventFilter, QSettings, QPoint, QMimeData
from PyQt5.QtGui import QIcon
from PyQt5.QtMultimedia import QAudioInput, QAudioFormat, QAudioDeviceInfo, QAudio
import engine, win
from pill import Pill

ROOT = Path(__file__).resolve().parent
TAGS = {"code": "CODE", "terminal": "TERM", "chat": "CHAT", "default": "TEXT"}
NO_HISTORY = 'application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"'
OPTIONS = [("autopaste", "Paste into the app in front", True), ("polish", "Polish with GPT-4.1", True),
           ("live", "Show live words", True), ("screen", "Send a screenshot of the front window", True),
           ("idle", "Show the idle bar", True)]

class Trigger:
    """Right Ctrl: hold to talk, double-tap to lock, tap again to finish. Right Ctrl+Z swaps the last paste to raw."""
    HOLD, GAP = .30, .35
    def __init__(self, ctl, later=None, now=time.monotonic):
        self.ctl, self.now = ctl, now
        self.later = later or (lambda ms, fn: QTimer.singleShot(ms, fn))
        self.down = self.started = self.consumed = self.locked = self.pending = self.swap = False
        self.down_at, self.token = 0.0, None
    def key(self, vk, down):
        if vk == win.RCTRL:
            if down and not self.down:
                self.down, self.down_at, self.swap = True, self.now(), False
                self.consumed = self.press()
            elif not down and self.down:
                self.down = False
                if self.swap: self.ctl.act(self.ctl.swap_raw)
                elif not self.consumed: self.release()
            return False
        if vk == win.ESC and down and self.ctl.mode != "idle":
            self.locked = self.pending = False
            self.ctl.act(self.ctl.cancel)
            return True
        if self.down and down:  # Right Ctrl used as a modifier
            if self.started: self.ctl.act(self.ctl.abort)
            self.started, self.consumed = False, True
            if vk == win.KEY_Z and self.ctl.takes:
                self.swap = True
                return True
        return False
    def press(self):
        self.started = False
        mode = self.ctl.mode
        if mode == "error": self.ctl.act(self.ctl.retry)
        elif mode == "live":
            if self.pending:
                self.pending, self.locked = False, True
                self.ctl.act(self.ctl.lock)
            else:
                self.locked = False
                self.ctl.act(self.ctl.finish)
        elif mode == "idle":
            self.locked, self.started = False, True
            self.ctl.act(self.ctl.start)
            return False
        return True
    def release(self):
        if not self.started: return
        if self.now() - self.down_at >= self.HOLD:
            self.started = False
            self.ctl.act(self.ctl.finish)
            return
        self.pending, self.token = True, object()
        token = self.token
        self.later(int(self.GAP * 1000), lambda: self.expire(token))
    def expire(self, token):
        if self.pending and self.token is token:  # a lone short tap: drop it quietly
            self.pending = False
            self.ctl.abort()

class Keys(QAbstractNativeEventFilter):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
    def nativeEventFilter(self, kind, msg):
        event = wintypes.MSG.from_address(int(msg))
        if event.message == 0x312 and event.wParam == 121:
            QTimer.singleShot(0, self.ctl.toggle)
            return True, 0
        return False, 0

class Lilt(QObject):
    heard = pyqtSignal(int, int, str, str)
    polished = pyqtSignal(int, str, str)
    shot = pyqtSignal(int, str)

    def __init__(self, hooks=True):
        super().__init__()
        self.settings = QSettings("Lilt", "Lilt")
        self.mode, self.serial, self.takes = "idle", 0, []
        self.capture = self.stream = None
        self.segs, self.cur, self.ctx = [], bytearray(), {}
        self.flash_token = None
        self.act = lambda fn: QTimer.singleShot(0, fn)
        self.trigger = Trigger(self)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.watchdog = QTimer(self, singleShot=True)
        self.watchdog.timeout.connect(lambda: self.deliver(engine.plain(self.raw), "raw"))
        self.heard.connect(self.on_heard)
        self.polished.connect(self.on_polished)
        self.shot.connect(lambda serial, img: serial == self.serial and self.ctx.__setitem__("image", img))
        self.opt = {}
        for name, label, default in OPTIONS:
            a = QAction(label, self, checkable=True)
            a.setChecked(self.settings.value(name, default, type=bool))
            a.toggled.connect(lambda on, n=name: self.setting(n, on))
            self.opt[name] = a
        self.pill = Pill()
        self.pill.idle_opacity = self.settings.value("opacity", 45, type=int) / 100
        anchor = self.settings.value("anchor")
        if isinstance(anchor, QPoint) and QApplication.screenAt(anchor): self.pill.anchor = anchor
        self.pill.toggleScreen.connect(self.opt["screen"].toggle)
        self.pill.openLog.connect(self.open_log)
        self.pill.menu.connect(lambda at: self.build_menu().exec_(at))
        self.pill.moved.connect(lambda at: self.settings.setValue("anchor", at))
        self.log = Log(self)
        self.sync_pill()
        self.pill.show_state("idle")
        self.hook = self.tray = None
        self.hot = False
        if hooks:
            self.hook = win.Hook(self.trigger.key)
            self.keys = Keys(self)
            QApplication.instance().installNativeEventFilter(self.keys)
            self.hot = bool(win.user.RegisterHotKey(None, 121, 0x4003, 0x20))
            self.tray = QSystemTrayIcon(QIcon(str(ROOT / "lilt.ico")), self)
            self.tray.setContextMenu(self.build_menu())
            self.tray.activated.connect(lambda why: why == QSystemTrayIcon.Trigger and self.open_log())
            self.tray.setToolTip("Lilt · hold Right Ctrl to talk")
            self.tray.show()

    # ---- settings ----------------------------------------------------------
    def on(self, name): return self.opt[name].isChecked()
    def setting(self, name, on):
        self.settings.setValue(name, on)
        self.sync_pill()
    def sync_pill(self):
        self.pill.screen_ctx, self.pill.show_idle = self.on("screen"), self.on("idle")
        self.pill.place()
        self.pill.update()
    def set_opacity(self, value):
        self.settings.setValue("opacity", value)
        self.pill.idle_opacity = value / 100
        self.pill.place()
    def build_menu(self):
        menu = QMenu()
        menu.addAction("Open log and settings", self.open_log)
        menu.addAction("Copy last take", lambda: self.takes and self.copy(self.takes[0]["text"]))
        menu.addSeparator()
        for name in ("screen", "live", "polish", "autopaste", "idle"): menu.addAction(self.opt[name])
        menu.addSeparator()
        menu.addAction("Edit glossary", lambda: os.startfile(str(engine.glossary_file())))
        menu.addAction("Edit styles", lambda: os.startfile(str(ROOT / "modes.txt")))
        menu.addSeparator()
        menu.addAction("Quit Lilt", self.quit)
        self._menu = menu
        return menu
    def open_log(self):
        self.log.refresh()
        self.log.show()
        self.log.raise_()
        self.log.activateWindow()

    # ---- take lifecycle ----------------------------------------------------
    def own(self): return {int(self.pill.winId()), int(self.log.winId())}
    def context(self):
        hwnd = win.foreground()
        proc = win.process(hwnd) if hwnd else ""
        name, rules = engine.mode_for(proc)
        clip = QApplication.clipboard().text()
        self.ctx = {"hwnd": hwnd, "app": proc, "title": win.title(hwnd) if hwnd else "", "mode": name, "rules": rules,
                    "clipboard": clip if clip.strip() and (not self.takes or clip != self.takes[0]["text"]) else "",
                    "image": None}
        if self.on("screen") and win.typable(hwnd, self.own()):
            serial = self.serial + 1
            def grab():
                try: self.shot.emit(serial, win.screenshot(hwnd) or "")
                except Exception: pass
            threading.Thread(target=grab, daemon=True).start()
    def start(self):
        if self.mode != "idle": return
        self.context()
        if not self.open_mic():
            self.note("NO MIC", "check Windows input and permissions")
            return
        self.begin()
    def open_mic(self):
        fmt = QAudioFormat()
        fmt.setCodec("audio/pcm")
        fmt.setChannelCount(1)
        fmt.setSampleRate(16000)
        fmt.setSampleSize(16)
        fmt.setByteOrder(QAudioFormat.LittleEndian)
        fmt.setSampleType(QAudioFormat.SignedInt)
        self.capture = QAudioInput(QAudioDeviceInfo.defaultInputDevice(), fmt, self)
        self.stream = self.capture.start()
        if not self.stream or self.capture.error() != QAudio.NoError:
            self.release()
            return False
        self.timer.start(30)
        return True
    def begin(self):
        self.serial += 1
        self.segs, self.cur = [], bytearray()
        self.cur_speech = self.total_speech = self.silence = 0.0
        self.floor, self.started, self.raw = 300.0, time.monotonic(), ""
        self.mode = "live"
        self.pill.lock, self.pill.app = "", TAGS.get(self.ctx.get("mode"), "TEXT")
        self.render()
    def lock(self):
        if self.mode == "live":
            self.pill.lock = "LOCK"
            self.render()
    def toggle(self):
        if self.mode == "live":
            self.trigger.locked = False
            self.finish()
        elif self.mode == "error": self.retry()
        elif self.mode == "idle":
            self.start()
            if self.mode == "live":
                self.trigger.locked = True
                self.lock()
    def poll(self):
        if self.capture.error() not in (QAudio.NoError, QAudio.UnderrunError):
            self.cancel()
            self.note("INPUT LOST", "check the microphone and try again")
            return
        self.consume(bytes(self.stream.readAll()))
        if time.monotonic() - self.started >= 300: self.finish()
        else: self.render()
    def consume(self, chunk):
        self.cur.extend(chunk)
        samples = array.array("h", chunk[:len(chunk) // 2 * 2])
        if not samples: return
        rms = math.sqrt(sum(s * s for s in samples) / len(samples))
        self.floor = rms if rms < self.floor else self.floor + (rms - self.floor) * .002
        ms = len(samples) / 16
        if rms > max(260, self.floor * 2.5):
            self.cur_speech += ms
            self.total_speech += ms
            self.silence = 0
        else:
            self.silence += ms
        step = max(1, len(samples) // 96)
        self.pill.feed([s / 32768 for s in samples[-step * 96::step]], min(1, math.sqrt(max(map(abs, samples)) / 9000)))
        if (self.silence >= 550 and self.cur_speech >= 600) or len(self.cur) >= 25 * 32000: self.cut()
    def cut(self):
        pcm, speech = bytes(self.cur), self.cur_speech
        self.cur, self.cur_speech = bytearray(), 0.0
        if speech < 200: return  # silence only; Whisper invents words on silence
        self.segs.append({"audio": engine.wav(pcm), "text": None, "err": ""})
        self.transcribe(len(self.segs) - 1)
    def transcribe(self, i):
        serial, seg = self.serial, self.segs[i]
        prompt = engine.whisper_prompt(" ".join(s["text"] or "" for s in self.segs[:i]))
        def work():
            try: self.heard.emit(serial, i, engine.transcribe(seg["audio"], prompt), "")
            except ValueError as e: self.heard.emit(serial, i, "", str(e)[:90])
            except Exception: self.heard.emit(serial, i, "", "Connection failed.")
        threading.Thread(target=work, daemon=True).start()
    def on_heard(self, serial, i, text, err):
        if serial != self.serial or i >= len(self.segs): return
        self.segs[i].update(text=None if err else text, err=err)
        if self.mode in ("live", "busy"): self.render()
        if self.mode == "busy": self.advance()
    def heard_text(self): return " ".join(s["text"] for s in self.segs if s["text"])
    def finish(self):
        if self.mode != "live": return
        if self.stream: self.consume(bytes(self.stream.readAll()))
        self.release()
        self.cut()
        if self.total_speech < 300 or not self.segs:
            self.reset()
            self.note("TOO QUIET", "nothing to send · try again")
            return
        self.mode, self.stopped = "busy", time.monotonic()
        self.render()
        self.advance()
    def advance(self):
        if any(s["text"] is None and not s["err"] for s in self.segs): return
        if any(s["err"] for s in self.segs):
            self.mode = "error"
            self.render()
            return
        self.raw = self.heard_text().strip()
        if not self.raw:
            self.reset()
            self.note("NO WORDS", "nothing heard · try again")
            return
        if not self.on("polish"):
            self.deliver(engine.plain(self.raw), "raw")
            return
        serial, raw, ctx = self.serial, engine.substitute(self.raw), dict(self.ctx)
        def work():
            try: self.polished.emit(serial, engine.polish(raw, ctx), "")
            except Exception as e: self.polished.emit(serial, "", str(e)[:90] or "failed")
        threading.Thread(target=work, daemon=True).start()
        self.watchdog.start(int(engine.POLISH_TIMEOUT * 1000 + 1500))
    def on_polished(self, serial, text, err):
        if serial != self.serial or self.mode != "busy": return
        if text: self.deliver(text, "polished")
        else: self.deliver(engine.plain(self.raw), "raw")
    def deliver(self, text, kind):
        if self.mode != "busy": return
        self.watchdog.stop()
        target = win.foreground()
        paste = self.on("autopaste") and win.typable(target, self.own())
        take = {"at": time.strftime("%H:%M"), "app": self.ctx.get("app", ""), "mode": self.ctx.get("mode", "default"),
                "raw": engine.plain(self.raw), "text": text, "kind": kind, "how": "pasted" if paste else "copied",
                "secs": round(time.monotonic() - self.stopped, 1)}
        self.takes = [take] + self.takes[:19]
        self.reset()
        self.paste(text) if paste else self.copy(text)
        tag = TAGS.get(take["mode"], "TEXT")
        how = ("PASTED " if paste else "COPIED ") + ("RAW" if kind == "raw" else "· " + tag)
        self.flash("done", f"{how} · {take['secs']}s", text)
        self.log.refresh()
    def retry(self):
        if self.mode != "error": return
        self.mode = "busy"
        for i, s in enumerate(self.segs):
            if s["err"]:
                s["err"] = ""
                self.transcribe(i)
        self.render()
    def release(self):
        self.timer.stop()
        if self.capture:
            self.capture.stop()
            self.capture.deleteLater()
        self.capture = self.stream = None
    def reset(self):
        self.serial += 1
        self.release()
        self.watchdog.stop()
        self.segs, self.cur, self.mode = [], bytearray(), "idle"
        self.trigger.locked = self.trigger.pending = False
    def abort(self):
        if self.mode == "live":
            self.reset()
            self.pill.show_state("idle")
    def cancel(self):
        if self.mode == "idle": return
        uploaded = self.mode != "live"
        self.reset()
        self.flash("note", "DISCARDED", "result ignored" if uploaded else "nothing was sent", 1200)

    # ---- output ------------------------------------------------------------
    def paste(self, text):
        cb = QApplication.clipboard()
        saved = QMimeData()
        old = cb.mimeData()
        for f in old.formats() if old else []:
            saved.setData(f, old.data(f))
        data = QMimeData()
        data.setText(text)
        data.setData(NO_HISTORY, b"")
        cb.setMimeData(data)
        QTimer.singleShot(60, lambda: win.chord(win.CTRL, win.KEY_V))
        def restore():
            if cb.text() == text: cb.setMimeData(saved)
        QTimer.singleShot(900, restore)
    def copy(self, text):
        QApplication.clipboard().setText(text)
    def swap_raw(self):
        if self.mode != "idle" or not self.takes: return
        take = self.takes[0]
        if take["raw"] == take["text"]:
            self.flash("note", "ALREADY RAW", take["text"])
            return
        take["text"], take["raw"] = take["raw"], take["text"]
        if take["how"] == "pasted" and win.typable(win.foreground(), self.own()):
            win.chord(win.CTRL, win.KEY_Z)
            QTimer.singleShot(150, lambda: self.paste(take["text"]))
            self.flash("done", "SWAPPED", take["text"])
        else:
            self.copy(take["text"])
            self.flash("done", "COPIED SWAP", take["text"])
        self.log.refresh()

    # ---- pill --------------------------------------------------------------
    def render(self):
        live = self.heard_text() if self.on("live") else ""
        tag = TAGS.get(self.ctx.get("mode"), "TEXT")
        if self.mode == "live":
            s = int(time.monotonic() - self.started)
            hint = "  ·  TAP TO END" if self.pill.lock else ""
            self.pill.show_state("live", f"● REC {s // 60:02}:{s % 60:02}  ·  {tag}{hint}", live)
        elif self.mode == "busy":
            heard = all(s["text"] is not None for s in self.segs)
            self.pill.show_state("busy", ("POLISHING" if heard else "TRANSCRIBING") + f"  ·  {tag}", live)
        elif self.mode == "error":
            err = next((s["err"] for s in self.segs if s["err"]), "")
            self.pill.show_state("error", "NO SIGNAL  ·  R-CTRL RETRY", err + " Esc drops it.")
    def note(self, status, text):
        self.flash("note", status, text, 2400)
    def flash(self, state, status, text, ms=1900):
        self.pill.lock = ""
        self.pill.show_state(state, status, text)
        token = self.flash_token = object()
        QTimer.singleShot(ms, lambda: self.flash_token is token and self.mode == "idle" and self.pill.show_state("idle"))
    def quit(self):
        self.reset()
        if self.hook: self.hook.close()
        if self.hot: win.user.UnregisterHotKey(None, 121)
        if self.tray: self.tray.hide()
        QApplication.instance().quit()

class Log(QWidget):
    """The intentional window: recent takes, raw versus polished, and settings."""
    def __init__(self, ctl):
        super().__init__(None, Qt.Window)
        self.ctl = ctl
        self.setWindowTitle("Lilt · Log")
        self.setWindowIcon(QIcon(str(ROOT / "lilt.ico")))
        self.resize(760, 520)
        main = QVBoxLayout(self)
        main.setContentsMargins(24, 18, 24, 18)
        main.setSpacing(12)
        head = QHBoxLayout()
        brand = QLabel("LILT")
        brand.setObjectName("brand")
        head.addWidget(brand)
        sub = QLabel("FIELD LOG  ·  KEPT IN MEMORY, GONE ON QUIT")
        sub.setObjectName("dim")
        head.addWidget(sub)
        head.addStretch()
        for text, path in (("Glossary", engine.glossary_file), ("Styles", lambda: ROOT / "modes.txt")):
            b = QPushButton(text)
            b.clicked.connect(lambda _, p=path: os.startfile(str(p())))
            head.addWidget(b)
        main.addLayout(head)
        body = QHBoxLayout()
        body.setSpacing(14)
        self.list = QListWidget()
        self.list.setFixedWidth(250)
        self.list.currentRowChanged.connect(self.pick)
        body.addWidget(self.list)
        right = QVBoxLayout()
        right.setSpacing(6)
        self.meta = QLabel("No takes yet. Hold Right Ctrl anywhere and talk.")
        self.meta.setObjectName("dim")
        right.addWidget(self.meta)
        self.text = QPlainTextEdit()
        self.text.setObjectName("vfd")
        right.addWidget(self.text, 3)
        raw = QLabel("RAW WHISPER")
        raw.setObjectName("dim")
        right.addWidget(raw)
        self.raw = QPlainTextEdit(readOnly=True)
        right.addWidget(self.raw, 2)
        row = QHBoxLayout()
        row.addStretch()
        for text, fn in (("Copy raw", lambda: ctl.copy(self.raw.toPlainText())),
                         ("Copy text", lambda: ctl.copy(self.text.toPlainText()))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        b.setObjectName("primary")
        right.addLayout(row)
        body.addLayout(right, 1)
        main.addLayout(body, 1)
        opts = QHBoxLayout()
        opts.setSpacing(16)
        for name in ("autopaste", "polish", "live", "screen", "idle"):
            box = QCheckBox(ctl.opt[name].text())
            box.setChecked(ctl.opt[name].isChecked())
            box.toggled.connect(ctl.opt[name].setChecked)
            ctl.opt[name].toggled.connect(box.setChecked)
            opts.addWidget(box)
        opts.addStretch()
        main.addLayout(opts)
        dial = QHBoxLayout()
        label = QLabel("IDLE BAR OPACITY")
        label.setObjectName("dim")
        dial.addWidget(label)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(10, 100)
        slider.setValue(int(ctl.pill.idle_opacity * 100))
        slider.setFixedWidth(180)
        slider.valueChanged.connect(ctl.set_opacity)
        dial.addWidget(slider)
        dial.addStretch()
        keys = QLabel("HOLD R-CTRL TALK  ·  DOUBLE-TAP LOCK  ·  CTRL+ALT+SPACE TOGGLE  ·  ESC DROP  ·  R-CTRL+Z RAW")
        keys.setObjectName("dim")
        dial.addWidget(keys)
        main.addLayout(dial)
    def refresh(self):
        self.list.clear()
        for t in self.ctl.takes:
            first = " ".join(t["text"].split())[:60]
            QListWidgetItem(f"{t['at']}  {TAGS.get(t['mode'], 'TEXT')}\n{first}", self.list)
        if self.ctl.takes: self.list.setCurrentRow(0)
    def pick(self, row):
        if row < 0 or row >= len(self.ctl.takes): return
        t = self.ctl.takes[row]
        self.meta.setText(f"{t['at']}  ·  {t['app'] or 'unknown app'}  ·  {t['how']} {t['kind']}  ·  {t['secs']}s after release")
        self.text.setPlainText(t["text"])
        self.raw.setPlainText(t["raw"])
    def closeEvent(self, ev):
        ev.ignore()
        self.hide()

def app():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    a = QApplication(sys.argv)
    a.setStyle("Fusion")
    a.setQuitOnLastWindowClosed(False)
    a.setStyleSheet((ROOT / "style.qss").read_text(encoding="utf-8-sig"))
    return a

if __name__ == "__main__":
    from PyQt5.QtCore import QLockFile, QDir
    a = app()
    lock = QLockFile(QDir.tempPath() + "/lilt-dictation.lock")
    if not lock.tryLock(0):
        from PyQt5.QtWidgets import QMessageBox
        QMessageBox.information(None, "Lilt", "Lilt is already running. Hold Right Ctrl to talk.")
        sys.exit()
    lilt = Lilt()
    if lilt.tray:
        lilt.tray.showMessage("Lilt is on", "Hold Right Ctrl to talk. Double-tap to lock.", QIcon(str(ROOT / "lilt.ico")), 3000)
    if "--log" in sys.argv: lilt.open_log()
    sys.exit(a.exec_())
