import sys, os, math, time, array, threading, queue, json, base64, subprocess, html
from pathlib import Path
from PyQt5.QtWidgets import (QApplication, QWidget, QLabel, QHBoxLayout, QVBoxLayout,
    QListWidgetItem, QTextEdit, QLineEdit, QMenu, QAction, QSystemTrayIcon, QStackedWidget, QStyledItemDelegate, QStyle)
from PyQt5.QtCore import Qt, QTimer, QObject, pyqtSignal, QSettings, QPoint, QPointF, QRectF, QSize, QMimeData
from PyQt5.QtGui import QIcon, QFont, QFontMetricsF, QFontDatabase, QTextCursor, QTextBlockFormat
from PyQt5.QtMultimedia import QAudioInput, QAudioFormat, QAudioDeviceInfo, QAudio
import engine, win, console
from pill import Pill

ROOT = Path(__file__).resolve().parent
TAGS = {"code": "CODE", "terminal": "TERM", "chat": "CHAT", "default": "TEXT"}
PREROLL = 2 * 32000  # bytes: the last 2 s of 16 kHz 16-bit mono, prepended to each take
RESEND = 3.0  # seconds; a phrase normally comes back in about 1 s
PHRASE = 3000  # ms of speech a phrase needs before a pause can end it
VOICE = 800  # RMS a close voice reaches on this mic. A take needs 250 ms of it: quieter sound is the room or someone
             # else talking, which Whisper turns into "Thank you."
STOCK = {"thank you", "thank you very much", "thank you so much", "thanks for watching", "thank you for watching", "bye", "you"}
# What Whisper says over noise. A take that heard only one of these, and never reached 2 x VOICE for 200 ms, is noise;
# a real "thank you" said into the mic gets that loud.
OFFLINE_WAIT = 4000  # ms offline cleanup may take, plus 50 ms a word, before the plain transcript goes in
WINDOW = 15 * 60 * 32000  # bytes: the last 15 minutes, which always-on keeps in memory
UNREACHABLE = "Connection failed."
LOCAL_PYTHON = Path(r"C:\tmp\0_Work\stt-offline\.venv\Scripts\python.exe")
LOCAL_STT, LOCAL_CLEANUP = "local/parakeet-unified-en-0.6b-Q8_0", "local/stream-1-vocabulary-q4_k_m"  # what local.py runs
NO_HISTORY = 'application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"'
OPTIONS = [("autopaste", "Paste into the app in front", True), ("polish", "Polish with Qwen 3.8 Flash", True),
           ("live", "Show live words", True), ("screen", "Send a screenshot of the front window", True),
           ("full", "Transcribe the whole take again (slower)", False), ("idle", "Show the idle bar", True)]

class Trigger:
    """Right Alt: hold to talk, double-tap to lock, tap again to finish. Right Alt+Z swaps the last paste to raw.
    Ctrl+Alt+\\ turns always-on on and off; while it is on, Right Alt pastes the last 15 minutes instead.
    Right Alt never reaches apps on its own, so a bare tap cannot open a menu bar. Used with another key it is replayed
    as a real Alt before that key, so Right Alt+Tab and similar shortcuts still work. With Ctrl held it is never a take.
    Runs on the hook thread: it only flips its own flags and hands work to Qt through ctl.act.
    Windows can time the hook out and pass on a press we meant to swallow, so every release asks Windows whether Alt
    is really held and lifts it if so. A missed release (lock screen, elevated window) is recovered on the next key:
    a held Right Alt repeats, so silence longer than the keyboard's repeat delay means it is up."""
    HOLD, GAP = .30, .35
    def __init__(self, ctl, later=None, now=time.monotonic, stale=None):
        self.ctl, self.now = ctl, now
        self.later = later or (lambda ms, fn: ctl.act(lambda: QTimer.singleShot(ms, fn)))
        self.stale = stale if stale is not None else win.repeat_delay() + .4
        self.down = self.started = self.consumed = self.locked = self.pending = self.swap = self.passed = False
        self.fake = self.esc = False
        self.down_at, self.seen, self.token, self.scan = 0.0, 0.0, None, 0
    def key(self, vk, down, scan=0, extended=False):
        if vk == win.LCTRL and scan == win.ALTGR_CTRL:  # AltGr's synthetic Ctrl, sent just before Right Alt
            swallow = down or (self.fake and not win.is_held(win.LCTRL))
            self.fake = down
            return swallow
        if self.down and (vk != win.RALT or down):
            lost = not win.is_held(win.RALT) if self.passed else self.now() - self.seen > self.stale
            if lost: self.up()  # its release never reached us
        if vk == win.BACKSLASH and down and win.is_held(win.CTRL) and (self.down or win.is_held(win.ALT)):
            if self.started: self.ctl.act(self.ctl.abort)
            self.started, self.consumed = False, True
            self.ctl.act(self.ctl.toggle_always)
            return True
        if vk == win.RALT:
            if not down and not self.down: return False  # we never swallowed this press, so let the app see it end
            self.seen = self.now()
            if down and not self.down:
                self.down, self.down_at, self.swap, self.passed, self.scan = True, self.now(), False, False, scan
                if win.is_held(win.CTRL): self.started, self.consumed = False, True
                else: self.consumed = self.press()
            elif not down:
                self.up()
            return True
        if vk == win.ESC and self.esc:  # the rest of an Esc that cancelled; with Right Alt down it would be Alt+Esc
            self.esc = down
            return True
        if vk == win.ESC and down and self.ctl.mode != "idle":
            self.esc = True
            self.locked = self.pending = self.started = False
            self.consumed = True
            self.ctl.act(self.ctl.cancel)
            return True
        if self.down and down:  # Right Alt used as a modifier
            if self.started: self.ctl.act(self.ctl.abort)
            self.started, self.consumed = False, True
            if vk == win.KEY_Z and self.ctl.last and not self.passed:
                self.swap, self.seen = True, self.now()
                return True
            if not self.passed:  # replay Alt, then this key, so they arrive in order
                self.passed = True
                win.send(win.RALT, True, self.scan, True)
                win.send(vk, True, scan, extended)
                return True
        return False
    def up(self):
        self.down = self.passed = False
        win.release(win.RALT)
        if self.swap: self.ctl.act(self.ctl.swap_raw)
        elif not self.consumed: self.release()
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
        elif mode == "idle" and self.ctl.always:
            return False
        elif mode == "idle":
            self.locked, self.started = False, True
            self.ctl.act(self.ctl.start)
            return False
        return True
    def release(self):
        if self.ctl.always and self.ctl.mode == "idle":
            self.ctl.act(self.ctl.dump)
            return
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

class Local(QObject):
    """local.py, the on-device speech process. The first message starts it. It exits by itself after ten idle
    minutes, so its models hold memory only while in use, or after a failed cleanup; the next message starts it again.
    A message sent as it exits is dropped, and the {"op": "exit"} reply that follows fails whatever waited on it."""
    reply = pyqtSignal(object)
    def __init__(self):
        super().__init__()
        self.proc, self.ready = None, False
    def send(self, **msg):
        if not self.proc or self.proc.poll() is not None:
            self.ready = False
            self.proc = subprocess.Popen([str(LOCAL_PYTHON), "-I", str(ROOT / "local.py")], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=open(ROOT / "local.log", "wb"),
                                         creationflags=subprocess.CREATE_NO_WINDOW)
            threading.Thread(target=self.read, args=(self.proc,), daemon=True).start()
        try:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            self.proc.stdin.flush()
        except OSError:
            pass
    def read(self, proc):
        for line in proc.stdout:
            self.reply.emit(json.loads(line))
        if proc is self.proc: self.reply.emit({"op": "exit"})
    def stop(self):
        if self.proc and self.proc.poll() is None: self.proc.terminate()

class Lilt(QObject):
    heard = pyqtSignal(int, int, str, str)
    call = pyqtSignal(object)  # runs a function on the Qt thread; the keyboard hook lives on its own thread
    polished = pyqtSignal(int, str, str)
    shot = pyqtSignal(int, str)

    def __init__(self, hooks=True):
        super().__init__()
        self.settings = QSettings("Lilt", "Lilt")
        self.mode, self.serial, self.takes, self.take_id = "idle", 0, engine.history(20), ""
        self.last = None  # the newest take pasted since Lilt started, which Right Alt+Z can swap
        self.capture = self.stream = None
        self.fed_at = 0.0
        self.ring, self.take = bytearray(), bytearray()  # pre-roll and whole-take audio, in memory only
        self.segs, self.cur, self.ctx, self.raw = [], bytearray(), {}, ""
        self.full = {"audio": b"", "text": None, "err": ""}
        self.pcm, self.offline, self.marks = b"", False, {}
        self.always, self.gen, self.gen_start, self.sent = False, 0, 0, 0
        self.window, self.lines = bytearray(), []
        self.local = Local()
        self.local.reply.connect(self.on_local)
        self.flash_token = None
        self.call.connect(lambda fn: fn())
        self.act = self.call.emit
        self.trigger = Trigger(self)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.health = QTimer(self)
        self.health.timeout.connect(self.check_mic)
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
        self.always_action = QAction("Always on: Right Alt pastes the last 15 min (Ctrl+Alt+\\)", self, checkable=True)
        self.always_action.triggered.connect(lambda: self.toggle_always())
        self.pill = Pill()
        self.pill.idle_opacity = self.settings.value("opacity", 45, type=int) / 100
        anchor = self.settings.value("anchor")
        if isinstance(anchor, QPoint) and QApplication.screenAt(anchor): self.pill.anchor = anchor
        self.pill.toggleScreen.connect(self.opt["screen"].toggle)
        self.pill.openLog.connect(self.open_log)
        self.pill.menu.connect(lambda at: self.build_menu().exec_(at))
        self.pill.moved.connect(lambda at: self.settings.setValue("anchor", at))
        self.log = Log(self)
        self.log.refresh()
        self.sync_pill()
        self.pill.show_state("idle")
        self.hook = self.tray = None
        if hooks:
            self.hook = win.Hook(self.trigger.key)
            self.tray = QSystemTrayIcon(QIcon(str(ROOT / "lilt.ico")), self)
            self.tray.setContextMenu(self.build_menu())
            self.tray.activated.connect(lambda why: why == QSystemTrayIcon.Trigger and self.open_log())
            self.tray.setToolTip("Lilt: hold Right Alt to talk")
            self.tray.show()
            self.open_mic()  # stays open so the 2 s before a take can be prepended
            self.health.start(5000)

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
        menu.addAction("Copy last take", self.copy_last)
        menu.addSeparator()
        menu.addAction(self.always_action)
        for name in ("screen", "live", "polish", "full", "autopaste", "idle"): menu.addAction(self.opt[name])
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
        self.ctx = {"hwnd": hwnd, "app": proc, "title": win.title(hwnd) if hwnd else "", "mode": name, "rules": rules,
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
        if not self.mic_ready():
            self.note("NO MIC", "check Windows input and permissions")
            return
        self.begin()
    def mic_ready(self):
        return bool(self.capture) or self.open_mic()
    def check_mic(self):
        """Between takes, reopen a stalled or failed input (after sleep, unplug or error). Qt names every input
        "Default Input Device", so a change of default device cannot be seen from here."""
        if self.mode == "live": return
        if self.capture and time.monotonic() - self.fed_at > 3: self.close_mic()
        self.mic_ready()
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
            self.close_mic()
            return False
        self.ring, self.fed_at = bytearray(), time.monotonic()
        self.timer.start(30)
        return True
    def begin(self):
        threading.Thread(target=engine.warm, daemon=True).start()
        self.serial += 1
        self.segs, self.cur, self.take = [], bytearray(), bytearray()
        self.full = {"audio": b"", "text": "", "err": ""}
        self.cur_speech = self.voiced = self.loud = self.silence = self.fresh = 0.0
        self.floor, self.started, self.raw = 300.0, time.monotonic(), ""
        self.mode = "live"
        self.pill.lock, self.pill.app = "", TAGS.get(self.ctx.get("mode"), "TEXT")
        pre, self.ring = bytes(self.ring), bytearray()
        for i in range(0, len(pre), 960): self.consume(pre[i:i + 960], fresh=False)
        self.render()
    def lock(self):
        if self.mode == "live":
            self.pill.lock = "LOCK"
            self.render()
    def poll(self):
        if self.capture.error() not in (QAudio.NoError, QAudio.UnderrunError):
            self.close_mic()
            if self.mode == "live":
                self.cancel()
                self.note("INPUT LOST", "check the microphone and try again")
            return
        chunk = bytes(self.stream.readAll())
        if chunk: self.fed_at = time.monotonic()
        if self.always and chunk: self.listen(chunk)
        if self.mode != "live":  # between takes: keep only the last 2 s, in memory
            self.ring.extend(chunk)
            del self.ring[:-PREROLL]
            return
        self.consume(chunk)
        if time.monotonic() - self.started >= 300: self.finish()
        else: self.render()
    def consume(self, chunk, fresh=True):
        self.cur.extend(chunk)
        self.take.extend(chunk)
        samples = array.array("h", chunk[:len(chunk) // 2 * 2])
        if not samples: return
        rms = math.sqrt(sum(s * s for s in samples) / len(samples))
        self.floor = rms if rms < self.floor else self.floor + (rms - self.floor) * .002
        ms = len(samples) / 16
        if fresh: self.fresh += ms
        if rms > max(260, self.floor * 2.5):
            self.cur_speech += ms
            self.silence = 0
        else:
            self.silence += ms
        if rms > max(VOICE, self.floor * 6): self.voiced += ms
        if rms > VOICE * 2: self.loud += ms
        step = max(1, len(samples) // 96)
        self.pill.feed([s / 32768 for s in samples[-step * 96::step]], min(1, math.sqrt(max(map(abs, samples)) / 9000)))
        # No phrase leaves before a lone tap could still drop the take, even if the pre-roll held a pause.
        if self.fresh < 700: return
        if (self.silence >= 550 and self.cur_speech >= PHRASE) or len(self.cur) >= 25 * 32000: self.cut()
    def cut(self):
        pcm, speech = bytes(self.cur), self.cur_speech
        self.cur, self.cur_speech = bytearray(), 0.0
        if speech < 200: return  # silence only; Whisper invents words on silence
        self.segs.append({"audio": engine.wav(pcm), "text": None, "err": ""})
        self.transcribe(len(self.segs) - 1)
    def transcribe(self, i):
        """A phrase not back after RESEND seconds is sent again, and the first successful answer wins: now and then
        one request hangs for most of a minute while others answer in a second."""
        serial, seg = self.serial, self.segs[i]
        prompt = engine.whisper_prompt(" ".join(s["text"] or "" for s in self.segs[:i]))
        answers = queue.Queue()
        def call():
            try: answers.put((engine.transcribe(seg["audio"], prompt), ""))
            except ValueError as e: answers.put(("", str(e)[:90]))
            except Exception: answers.put(("", UNREACHABLE))
        def work():
            threading.Thread(target=call, daemon=True).start()
            try: text, err = answers.get(timeout=RESEND)
            except queue.Empty:
                threading.Thread(target=call, daemon=True).start()
                text, err = answers.get()
                if err: text, err = answers.get()
            self.heard.emit(serial, i, text, err)
        threading.Thread(target=work, daemon=True).start()
    def transcribe_full(self):
        """The whole take in one Whisper call, in parallel with the phrases, so no words are lost at the cuts."""
        serial, full = self.serial, self.full
        timeout = 10 + len(full["audio"]) / 32000 / 5
        def work():
            try: self.heard.emit(serial, -1, engine.transcribe(full["audio"], engine.whisper_prompt(), timeout), "")
            except Exception as e: self.heard.emit(serial, -1, "", str(e)[:90] or "failed")
        threading.Thread(target=work, daemon=True).start()
    def on_heard(self, serial, i, text, err):
        if serial != self.serial or i >= len(self.segs): return
        (self.full if i < 0 else self.segs[i]).update(text=None if err else text, err=err)
        if self.mode == "busy": self.marks["full_s" if i < 0 else "phrases_s"] = self.since()
        if self.mode in ("live", "busy"): self.render()
        if self.mode == "busy": self.advance()
    def heard_text(self): return " ".join(s["text"] for s in self.segs if s["text"])
    def finish(self):
        if self.mode != "live": return
        if self.stream: self.consume(bytes(self.stream.readAll()))
        quiet = self.voiced < 250  # then the last phrase is not sent either
        if not quiet: self.cut()
        if quiet or not self.segs:
            self.reset()
            self.note("TOO QUIET", "nothing to send · try again")
            return
        self.mode, self.stopped, self.marks = "busy", time.monotonic(), {}
        self.pcm, self.take = bytes(self.take), bytearray()
        if self.on("full"):
            self.full = {"audio": engine.wav(self.pcm), "text": None, "err": ""}
            self.transcribe_full()
        self.take_id = engine.take_id()
        threading.Thread(target=engine.keep, args=(self.pcm, self.take_id), daemon=True).start()
        self.render()
        self.advance()
    def advance(self):
        """Polish once every phrase has answered or, with the full pass on, once that has. If the full pass failed, use
        the phrases; if a phrase could not reach Core42, hand the take to go_local."""
        full = self.full
        if self.raw or self.offline or (full["text"] is None and not full["err"]): return
        if not full["text"]:
            if any(s["text"] is None and not s["err"] for s in self.segs): return
            if any(s["err"] == UNREACHABLE for s in self.segs):
                self.go_local()
                return
            if any(s["err"] for s in self.segs):
                self.mode = "error"
                self.render()
                return
        phrases = self.heard_text().strip()
        self.raw = (full["text"] or phrases).strip()
        stock = self.loud < 200 and " ".join("".join(c for c in self.raw.lower() if c.isalpha() or c == " ").split()) in STOCK
        if not self.raw or stock:
            self.reset()
            self.note("NO WORDS", "nothing heard · try again")
            return
        self.marks["speech_s"] = self.since()
        if not self.on("polish"):
            self.deliver(engine.plain(self.raw), "raw")
            return
        serial, raw, ctx = self.serial, engine.substitute(self.raw), dict(self.ctx)
        phrases = engine.substitute(phrases) if full["text"] else ""
        def work():
            try: self.polished.emit(serial, engine.polish(raw, ctx, phrases=phrases), "")
            except Exception as e: self.polished.emit(serial, "", str(e)[:90] or "failed")
        threading.Thread(target=work, daemon=True).start()
        self.watchdog.start(int(engine.POLISH_TIMEOUT * 1000 + 1500))
    def on_polished(self, serial, text, err):
        if serial != self.serial or self.mode != "busy": return
        if text: self.deliver(text, "polished")
        else: self.deliver(engine.plain(self.raw), "raw")
    def since(self): return round(time.monotonic() - self.stopped, 2)
    def deliver(self, text, kind):
        """timing splits the wait after release: speech_s until the transcript was ready (phrases_s and full_s say
        when the last phrase and the full pass answered), then cleanup_s until the text was ready to paste."""
        if self.mode != "busy": return
        self.watchdog.stop()
        timing, now = dict(self.marks), self.since()
        if "speech_s" in timing: timing["cleanup_s"] = round(now - timing["speech_s"], 2)
        target = win.foreground()
        paste = self.on("autopaste") and win.typable(target, self.own())
        local = self.offline or kind == "window"
        take = {"id": self.take_id, "at": time.strftime("%H:%M"), "app": self.ctx.get("app", ""),
                "mode": self.ctx.get("mode", "default"), "transcript": self.raw, "raw": engine.plain(self.raw),
                "text": text, "kind": kind, "how": "pasted" if paste else "copied",
                "stt": LOCAL_STT if local else f"{engine.HOST}/whisper-1",
                "cleanup": {"polished": f"{engine.HOST}/{engine.POLISH_MODEL}", "offline": LOCAL_CLEANUP}.get(kind),
                "audio_s": round(len(self.window if kind == "window" else self.pcm) / 32000, 1),
                "secs": round(now, 1), "timing": timing}
        engine.record(take)
        self.takes, self.last = [take] + self.takes[:19], take
        self.reset()
        self.paste(text) if paste else self.copy(text)
        tag = TAGS.get(take["mode"], "TEXT")
        how = ("PASTED " if paste else "COPIED ") + {"raw": "RAW", "window": "WINDOW", "offline": "OFFLINE"}.get(kind, "· " + tag)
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
    def close_mic(self):
        self.timer.stop()
        if self.capture:
            self.capture.stop()
            self.capture.deleteLater()
        self.capture = self.stream = None
        self.ring = bytearray()
    def reset(self):
        self.serial += 1
        self.watchdog.stop()
        self.segs, self.cur, self.take, self.mode = [], bytearray(), bytearray(), "idle"
        self.pcm, self.offline, self.marks = b"", False, {}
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

    # ---- always-on and on-device speech (local.py) ----------------------------
    def toggle_always(self):
        """Ctrl+Alt+\\: keep a transcript of the last 15 minutes, made on this machine as speech comes in, for Right
        Alt to paste raw. Audio stays in memory; only a pasted window is saved, like a take."""
        if self.mode != "idle": self.cancel()
        self.always, self.gen = not self.always, self.gen + 1
        self.window, self.lines, self.sent, self.gen_start = bytearray(), [], 0, 0
        self.always_action.setChecked(self.always)
        self.pill.always = self.always
        if self.always: self.note("ALWAYS ON", "Right Alt pastes the last 15 minutes · Ctrl+Alt+\\ stops")
        else: self.note("ALWAYS OFF", "its transcript and audio are discarded")
    def listen(self, chunk):
        self.local.send(op="audio", gen=self.gen, pcm=base64.b64encode(chunk).decode())
        self.window.extend(chunk)
        del self.window[:-WINDOW]
        self.sent += len(chunk) // 2
    def dump(self):
        if self.mode != "idle": return
        self.serial += 1
        self.mode, self.stopped, self.raw, self.marks = "busy", time.monotonic(), "", {}
        hwnd = win.foreground()
        self.ctx = {"app": win.process(hwnd) if hwnd else "", "mode": "default"}
        self.local.send(op="flush", id=self.serial)
        self.render()
    def go_local(self):
        """Core42 can't be reached: transcribe the take on the NPU, then clean it up on the GPU unless polish is off."""
        self.offline = True
        self.local.send(op="transcribe", id=self.serial, pcm=base64.b64encode(self.pcm).decode())
        self.render()
    def on_local(self, msg):
        op, window_start = msg["op"], self.sent - len(self.window) // 2
        if op == "segment":
            if self.always and msg["gen"] == self.gen:
                self.lines = [l for l in self.lines if l[1] > window_start] + [(self.gen_start + msg["start"], self.gen_start + msg["end"], msg["text"])]
            return
        if op in ("ready", "exit"): self.local.ready = op == "ready"
        if op == "exit" and self.always:
            self.gen, self.gen_start = self.gen + 1, self.sent
        if self.mode != "busy" or not (self.always or self.offline) or msg.get("id", self.serial) != self.serial: return
        if op == "exit" or msg.get("error"):
            if self.always:
                self.reset()
                self.note("NOT PASTED", "on-device speech stopped · Right Alt tries again")
            elif self.raw:
                self.deliver(engine.plain(self.raw), "raw")
            else:
                self.offline, self.mode = False, "error"
            self.render()
        elif op == "flushed":
            self.raw = " ".join(t for s, e, t in self.lines if e > window_start and t.strip())
            if not self.raw:
                self.reset()
                self.note("NOTHING YET", "no speech in the last 15 minutes")
                return
            self.marks["speech_s"] = self.since()
            self.take_id = engine.take_id()
            threading.Thread(target=engine.keep, args=(bytes(self.window), self.take_id), daemon=True).start()
            self.deliver(engine.plain(self.raw), "window")
        elif op == "transcribed":
            self.raw, self.marks["speech_s"] = msg["text"].strip(), self.since()
            if not self.raw:
                self.reset()
                self.note("NO WORDS", "nothing heard · try again")
            elif not self.on("polish"):
                self.deliver(engine.plain(self.raw), "offline")
            else:
                self.local.send(op="cleanup", id=self.serial, raw=engine.substitute(self.raw))
                self.watchdog.start(OFFLINE_WAIT + 50 * len(self.raw.split()))
                self.render()
        elif op == "cleaned":
            self.deliver(msg["text"], "offline")
        elif op == "ready":
            self.render()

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
    def copy_last(self):
        if not self.takes: return
        self.copy(self.takes[0]["text"])
        if self.mode == "idle": self.flash("done", "COPIED", self.takes[0]["text"])  # the clipboard shows nothing
    def swap_raw(self):
        if self.mode != "idle" or not self.last: return
        take = self.last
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
            step = "POLISHING" if self.raw else "TRANSCRIBING"
            if self.offline: step = "OFFLINE  ·  " + ("CLEANING UP" if self.raw else step)
            if self.always: step = "PASTING THE LAST 15 MIN"
            if (self.always or self.offline) and not self.local.ready: step = "LOADING ON-DEVICE SPEECH"
            self.pill.show_state("busy", f"{step}  ·  {tag}", live)
        elif self.mode == "error":
            err = next((s["err"] for s in self.segs if s["err"]), "")
            self.pill.show_state("error", "NO SIGNAL  ·  R-ALT RETRY", err + " Esc drops it.")
    def note(self, status, text):
        self.flash("note", status, text, 2400)
    def flash(self, state, status, text, ms=1900):
        self.pill.lock = ""
        self.pill.show_state(state, status, text)
        token = self.flash_token = object()
        QTimer.singleShot(ms, lambda: self.flash_token is token and self.mode == "idle" and self.pill.show_state("idle"))
    def quit(self):
        self.reset()
        self.health.stop()
        self.close_mic()
        self.local.stop()
        if self.hook: self.hook.close()
        win.release(win.RALT)
        if self.tray: self.tray.hide()
        QApplication.instance().quit()

APPS = {"msedge": "Edge", "ms-teams": "Teams", "Code": "VS Code", "WindowsTerminal": "Terminal", "chrome": "Chrome",
        "OUTLOOK": "Outlook", "notepad": "Notepad"}
KEYS = [("Hold [Right Alt]", "Talk, then let go to paste"),  # keys in brackets are drawn as keycaps
        ("Double-tap [Right Alt]", "Keep listening hands-free, then tap once to finish"),
        ("[Esc]", "Drop the take"),
        ("[Right Alt]+[Z]", "Swap the last paste for the plain transcript"),
        ("[Ctrl]+[Alt]+[\\]", "Turn always-on listening on or off")]
HINT = "Select a misheard word above to fill in Heard as."
LINK = '<a href="{}" style="color:#ffb54a;text-decoration:none">{}</a>'

def app_name(proc): return APPS.get(Path(proc).stem, Path(proc).stem) if proc else "Unknown app"

def when(t):
    """The take's time, with its day when that was not today."""
    day = t.get("id", "")[:8]
    if not day.isdigit() or day == time.strftime("%Y%m%d"): return t["at"]
    return time.strftime("%d %b ", time.strptime(day, "%Y%m%d")).lstrip("0") + t["at"]

def fill(box, text):
    """Plain text with room between the lines, which QTextEdit honours and QPlainTextEdit does not."""
    doc = box.document()
    doc.setUndoRedoEnabled(False)
    box.setPlainText(text)
    cur = QTextCursor(doc)
    cur.select(QTextCursor.Document)
    fmt = QTextBlockFormat()
    fmt.setLineHeight(150, QTextBlockFormat.ProportionalHeight)
    cur.mergeBlockFormat(fmt)
    doc.setUndoRedoEnabled(True)

class TakeRow(QStyledItemDelegate):
    """A take on the dial: when and where in the bar's spaced capitals, lit for the take on show, then the start of its
    text. The newest take grows in from the top."""
    def __init__(self, dial):
        super().__init__(dial)
        self.meta, self.body = console.mono(), QFont("Inter", 10)
    def sizeHint(self, option, index): return QSize(0, round(console.ROW * self.parent().growth(index.row())))
    def paint(self, p, option, index):
        t, r = index.data(Qt.UserRole), QRectF(option.rect)
        selected, grow = option.state & QStyle.State_Selected, self.parent().growth(index.row())
        fm, fb = QFontMetricsF(self.meta), QFontMetricsF(self.body)
        p.save()
        p.setClipRect(r)
        p.setOpacity(grow)
        p.translate(0, -14 * (1 - grow))
        p.setFont(self.meta)
        y = r.top() + 11 + (16 + fm.ascent() - fm.descent()) / 2
        for x, part in ((r.left() + 32, when(t)), (r.left() + 40 + fm.horizontalAdvance(when(t)), app_name(t["app"]))):
            if selected: console.glow(p, QPointF(x, y), part, console.LIT, 50)
            else:
                p.setPen(console.MUTED)
                p.drawText(QPointF(x, y), part)
        p.setFont(self.body)
        p.setPen(console.CREAM if selected else console.mix(console.DIM, console.HOVER, self.parent().hovered(index.row())))
        line = fb.elidedText(" ".join(t["text"].split()), Qt.ElideRight, r.width() - 44)
        p.drawText(QPointF(r.left() + 32, r.top() + 32 + (17 + fb.ascent() - fb.descent()) / 2), line)
        p.restore()

class Log(console.Body):
    """The window behind the tray, finished like the bar: recent takes on a tuning dial, and behind glass each take's
    text, what was heard, its voice and where the wait went; and a settings page."""
    def __init__(self, ctl):
        super().__init__(None, Qt.Window)
        self.ctl, self.top, self.lamps = ctl, None, console.Lamps(self)
        self.setWindowTitle("Lilt")
        self.setWindowIcon(QIcon(str(ROOT / "lilt.ico")))
        self.resize(960, 640)
        self.setMinimumSize(760, 520)
        win.frame(int(self.winId()), 0x2b2621, 0xf2e6d4, 0xb8703c)  # Windows 11 draws the title bar and edge to match
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(20)
        side = QWidget()
        side.setFixedWidth(244)
        bar = QVBoxLayout(side)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(10)
        self.list = console.Dial()
        self.list.setItemDelegate(TakeRow(self.list))
        self.list.currentRowChanged.connect(self.pick)
        self.list.itemPressed.connect(lambda _: self.page(0))
        bar.addWidget(console.Ring(12, console.dial_well, self.list), 1)
        bar.addWidget(console.Grille())
        self.nav = console.Nav("Settings", self.lamps)
        self.nav.clicked.connect(lambda: self.page(1))
        bar.addWidget(self.nav)
        root.addWidget(side)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.take_page())
        self.pages.addWidget(self.settings_page())
        screen = console.Ring(16, console.screen_well, self.pages)
        self.glass = console.Glass(screen)
        root.addWidget(screen, 1)

    def take_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.title, self.when = QLabel("No takes yet", objectName="title"), QLabel(objectName="when")
        head.addWidget(self.title)
        head.addWidget(self.when)
        head.addStretch()
        self.scope = console.Scope()  # the take's voice
        head.addWidget(self.scope)
        head.addSpacing(2)
        self.copy = console.Button("Copy text", "primary")
        copied = console.Swap(self.copy, "Copied")
        self.copy.clicked.connect(lambda: (self.ctl.copy(self.text.toPlainText()), copied.fire()))
        head.addWidget(self.copy)
        v.addLayout(head)
        v.addSpacing(6)
        self.facts = console.Readout()  # how it went in and where the wait went
        self.hint = QLabel("Hold Right Alt anywhere and talk.", objectName="note")
        v.addWidget(self.facts)
        v.addWidget(self.hint)
        self.body = QWidget()  # hidden until there is a take to show
        v.addWidget(self.body, 1)
        v.addStretch()  # takes the room while the body is hidden
        v = QVBoxLayout(self.body)
        v.setContentsMargins(0, 16, 0, 0)
        v.setSpacing(0)
        for w in (self.scope, self.copy, self.facts, self.body): w.hide()
        self.text = QTextEdit(objectName="take", acceptRichText=False)
        self.heat = console.Heat(self.text)
        v.addWidget(self.text, 3)
        v.addSpacing(18)
        label = QHBoxLayout()
        label.addWidget(console.tag("Before cleanup", "label"))
        label.addStretch()
        copy_raw = console.Button("Copy", "ghost")
        raw_copied = console.Swap(copy_raw, "Copied")
        copy_raw.clicked.connect(lambda: (self.ctl.copy(self.raw.toPlainText()), raw_copied.fire()))
        label.addWidget(copy_raw)
        v.addLayout(label)
        v.addSpacing(6)
        self.raw = QTextEdit(readOnly=True)
        v.addWidget(self.raw, 2)
        v.addSpacing(12)
        fix = QHBoxLayout()  # a misheard word and its spelling go into the glossary; selecting a word fills the first
        fix.setSpacing(8)
        self.heard, self.term = QLineEdit(placeholderText="Heard as"), QLineEdit(placeholderText="Should be")
        add = console.Button("Add to glossary")
        for w in (self.heard, self.term, add):
            (w.clicked if w is add else w.returnPressed).connect(self.add_fix)
            fix.addWidget(w)
        for box in (self.text, self.raw):
            box.selectionChanged.connect(lambda b=box: (s := " ".join(b.textCursor().selectedText().split())) and self.heard.setText(s))
        v.addLayout(fix)
        v.addSpacing(8)
        self.status = QLabel(HINT, objectName="note", textFormat=Qt.RichText, wordWrap=True)  # or a word to add
        self.status.linkActivated.connect(self.on_link)
        self.word = None
        v.addWidget(self.status)
        return page

    def settings_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(10)
        def heading(text):
            if v.count(): v.addSpacing(18)
            v.addWidget(console.tag(text, "heading"))
        def option(name):
            box = console.Rocker(self.ctl.opt[name].text(), self.lamps, checked=self.ctl.opt[name].isChecked())
            box.toggled.connect(self.ctl.opt[name].setChecked)
            self.ctl.opt[name].toggled.connect(box.setChecked)
            return box
        heading("Speech and cleanup")
        for name in ("polish", "screen", "full"): v.addWidget(option(name))
        files = QHBoxLayout()
        files.setSpacing(8)
        pair = []
        for text, path in (("Edit glossary", engine.glossary_file), ("Edit styles", lambda: ROOT / "modes.txt")):
            b = console.Button(text)
            b.clicked.connect(lambda _, p=path: os.startfile(str(p())))
            b.ensurePolished()
            files.addWidget(b)
            pair.append(b)
        wide = max(b.sizeHint().width() for b in pair)
        for b in pair: b.setMinimumWidth(wide)  # a matched pair
        files.addStretch()
        v.addSpacing(4)
        v.addLayout(files)
        heading("Pasting")
        v.addWidget(option("autopaste"))
        heading("Bar")
        v.addWidget(option("live"))
        idle = QHBoxLayout()
        idle.setSpacing(12)
        idle.addWidget(option("idle"))
        idle.addSpacing(12)
        idle.addWidget(QLabel("Opacity"))
        fader = console.Fader(int(self.ctl.pill.idle_opacity * 100), self.lamps)
        fader.valueChanged.connect(self.ctl.set_opacity)
        fader.setEnabled(self.ctl.opt["idle"].isChecked())
        self.ctl.opt["idle"].toggled.connect(fader.setEnabled)
        idle.addWidget(fader)
        idle.addStretch()
        v.addLayout(idle)
        heading("Keys")
        v.addWidget(console.Keys(KEYS))
        v.addStretch()
        return page

    def page(self, i):
        if i != self.pages.currentIndex(): self.glass.warm()
        self.pages.setCurrentIndex(i)
        self.nav.setChecked(i == 1)
        if i: self.list.clearSelection()
        elif self.list.currentItem(): self.list.currentItem().setSelected(True)
        self.list.viewport().update()
    def refresh(self):
        takes = self.ctl.takes
        landed = self.isVisible() and bool(takes) and takes[0].get("id") != self.top  # it came in with the window open
        self.top = takes[0].get("id") if takes else None
        self.list.clear()
        for t in takes:
            text = " ".join(t["text"].split())[:80]
            QListWidgetItem(f"{when(t)} {app_name(t['app'])}: {text}", self.list).setData(Qt.UserRole, t)
        if takes: self.list.setCurrentRow(0)
        if self.pages.currentIndex(): self.list.clearSelection()
        if landed:
            self.list.arrive()
            if not self.pages.currentIndex():
                self.heat.start()
                self.scope.sweep()
                self.facts.decode()
        if self.isVisible(): self.suggest()
    def showEvent(self, ev):
        self.suggest()  # worked out only while it can be seen: on a busy week it reads hundreds of takes
        super().showEvent(ev)
    def suggest(self, done=""):
        """The status line offers the word Lilt has misheard most often this week, unless it was skipped, after done:
        what the last click did."""
        skipped = self.ctl.settings.value("skipped", "", type=str).split("\n")
        self.word = next((w for w in engine.misheard() if w[0].lower() not in skipped), None)
        line = html.escape(done, quote=False)
        if self.word:
            term, heard, n = self.word
            said = [f"“{html.escape(h, quote=False)}”" for h in heard]
            said = ", ".join(said[:-1]) + " and " + said[-1] if len(said) > 1 else said[0]
            line += (" " if line else "") + (f'Lilt heard <span style="color:#f2e6d4">{html.escape(term, quote=False)}'
                     f'</span> as {said} in {n} takes this week. {LINK.format("add", "Add")}&nbsp;·&nbsp;{LINK.format("skip", "Skip")}')
        self.status.setText(line or HINT)
        self.status.setTextInteractionFlags(  # Tab reaches Add and Skip, and never stops on the plain hint
            Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard if self.word else Qt.NoTextInteraction)
    def on_link(self, link):
        term, heard, _ = self.word
        if link == "add":
            done = engine.add_hint(", ".join(heard), term) or f"Added {term}."
        else:
            skipped = [s for s in self.ctl.settings.value("skipped", "", type=str).split("\n") if s]
            self.ctl.settings.setValue("skipped", "\n".join(skipped + [term.lower()]))
            done = f"Skipped {term}."
        self.suggest(done)
    def pick(self, row):
        if row < 0 or row >= len(self.ctl.takes): return
        t = self.ctl.takes[row]
        for w in (self.scope, self.copy, self.facts, self.body): w.show()
        self.hint.hide()
        self.title.setText(app_name(t["app"]))
        self.when.setText(when(t))
        timing = t.get("timing", {})
        note = {"raw": "plain transcript", "offline": "cleaned up offline", "window": "always-on window"}.get(t["kind"])
        self.facts.set_items([(t["how"], f"{t['secs']:.1f} s")] + ([(note, "")] if note else []) + [
            (label, f"{timing[k]:.1f} s") for k, label in (("speech_s", "speech"), ("cleanup_s", "cleanup"), ("full_s", "full pass"))
            if k in timing])
        self.scope.set_trace(console.trace(engine.HISTORY / f"{t.get('id', '')}.wav"))
        self.heat.stop()
        fill(self.text, t["text"])
        fill(self.raw, t["raw"])
    def add_fix(self):
        heard, term = self.heard.text(), self.term.text()
        wrong = engine.add_hint(heard, term)
        if not wrong:
            self.heard.clear(); self.term.clear(); self.heard.setFocus()
        self.status.setText(html.escape(wrong or f"Added {' '.join(term.split())} for {' '.join(heard.split())}", quote=False))
    def closeEvent(self, ev):
        ev.ignore()
        self.hide()

def app():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    a = QApplication(sys.argv)
    a.setStyle("Fusion")
    a.setQuitOnLastWindowClosed(False)
    for font in (ROOT / "fonts").glob("*.ttf"): QFontDatabase.addApplicationFont(str(font))  # Inter, OFL (fonts/OFL.txt)
    a.setStyleSheet((ROOT / "style.qss").read_text(encoding="utf-8-sig"))
    return a

if __name__ == "__main__":
    from PyQt5.QtCore import QLockFile, QDir
    a = app()
    lock = QLockFile(QDir.tempPath() + "/lilt-dictation.lock")
    if not lock.tryLock(0):
        from PyQt5.QtWidgets import QMessageBox
        QMessageBox.information(None, "Lilt", "Lilt is already running. Hold Right Alt to talk.")
        sys.exit()
    lilt = Lilt()
    if lilt.tray:
        lilt.tray.showMessage("Lilt is on", "Hold Right Alt to talk. Double-tap to lock.", QIcon(str(ROOT / "lilt.ico")), 3000)
    if "--log" in sys.argv: lilt.open_log()
    sys.exit(a.exec_())
