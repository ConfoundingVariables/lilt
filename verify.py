"""Offline checks: no network, no microphone. Run with Lilt closed: python verify.py"""
import math, time, array, ctypes, json
from pathlib import Path
from unittest.mock import patch
import lilt, engine, win
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent
a = lilt.app()

# ---- engine -----------------------------------------------------------------
terms, subs = engine.glossary()
assert "Core42" in terms and ("log seek", "Logseq") in subs
assert engine.plain("core forty two and light llm. new paragraph next") == "Core42 and LiteLLM.\n\nnext"
assert "Core42" in engine.whisper_prompt("earlier words") and engine.whisper_prompt("earlier words").endswith("earlier words")
assert engine.mode_for("Code.exe")[0] == "code" and engine.mode_for("ms-teams.exe")[0] == "chat"
assert engine.mode_for("WindowsTerminal.exe")[0] == "terminal" and "newline" in engine.mode_for("pwsh.exe")[1]
name, rules = engine.mode_for("notepad.exe")
assert name == "default" and "bullets" in rules
sent = {}
def fake_post(path, body, ctype, timeout):
    sent.update(path=path, body=json.loads(body), timeout=timeout)
    return {"choices": [{"message": {"content": "```\nFixed text.\n```"}}]}
with patch.object(engine, "post", fake_post):
    out = engine.polish("fixed text", {"app": "Code.exe", "title": "lilt.py", "clipboard": "def polish()", "image": "QUJD",
                                       "mode": "code", "rules": "use backticks"})
assert out == "Fixed text.", out
msgs = sent["body"]["messages"]
assert sent["path"] == "/chat/completions" and sent["body"]["model"] == "gpt-5.1"
assert "use backticks" in msgs[0]["content"] and "Core42" in msgs[0]["content"]
assert "def polish()" in msgs[1]["content"][0]["text"] and msgs[1]["content"][1]["image_url"]["url"].endswith("QUJD")
print("engine ok")

# ---- trigger ----------------------------------------------------------------
class Fake:
    def __init__(self): self.mode, self.calls, self.takes = "idle", [], []
    def act(self, fn): fn()
    def __getattr__(self, n):
        if n in ("start", "finish", "abort", "lock", "cancel", "retry", "swap_raw"):
            return lambda: self.calls.append(n)
        raise AttributeError(n)
clock = [0.0]
def trig():
    f, later = Fake(), []
    return f, lilt.Trigger(f, later=lambda ms, fn: later.append(fn), now=lambda: clock[0]), later
R, D, U = win.RCTRL, True, False
f, t, later = trig()
clock[0] = 0; t.key(R, D); f.mode = "live"; clock[0] = .6; t.key(R, U)
assert f.calls == ["start", "finish"], f.calls                       # hold to talk
f, t, later = trig()
clock[0] = 0; t.key(R, D); f.mode = "live"; clock[0] = .1; t.key(R, U); later[0]()
assert f.calls == ["start", "abort"], f.calls                        # lone tap is dropped
f, t, later = trig()
clock[0] = 0; t.key(R, D); f.mode = "live"; clock[0] = .1; t.key(R, U)
clock[0] = .3; t.key(R, D); t.key(R, D); clock[0] = .35; t.key(R, U); later[0]()
clock[0] = 5; t.key(R, D); t.key(R, U)
assert f.calls == ["start", "lock", "finish"], f.calls               # double-tap locks, autorepeat ignored
f, t, later = trig()
t.key(R, D); f.mode = "live"; assert not t.key(0x43, D); t.key(R, U)
assert f.calls == ["start", "abort"], f.calls                        # Right Ctrl+C is not a take
f, t, later = trig(); f.takes = [1]
t.key(R, D); assert t.key(win.KEY_Z, D); t.key(R, U)
assert f.calls == ["start", "abort", "swap_raw"], f.calls            # Right Ctrl+Z swaps, Z swallowed
f, t, later = trig(); f.mode = "live"
assert t.key(win.ESC, D) and f.calls == ["cancel"]
f.mode = "idle"; assert not t.key(win.ESC, D)
f.mode = "error"; t.key(R, D); t.key(R, U); assert f.calls == ["cancel", "retry"]
print("trigger ok")

# ---- controller -------------------------------------------------------------
def tone(sec, amp=6000): return array.array("h", (int(amp * math.sin(i / 16000 * 2 * math.pi * 220)) for i in range(int(sec * 16000)))).tobytes()
def quiet(sec): return bytes(int(sec * 16000) * 2)
def feed(ctl, pcm):
    for i in range(0, len(pcm), 960): ctl.consume(pcm[i:i + 960])
def wait(ctl, mode="idle", ms=4000):
    for _ in range(ms // 20):
        if ctl.mode == mode: return
        QTest.qWait(20)
    raise AssertionError(f"stuck in {ctl.mode}")

ctl = lilt.Lilt(hooks=False)
ctl.act = lambda fn: fn()
for n in ("autopaste", "polish", "live", "screen"): ctl.opt[n].setChecked(True)
ctl.open_mic = lambda: True
ctl.context = lambda: setattr(ctl, "ctx", {"hwnd": 1, "app": "ms-teams.exe", "title": "Chat", "mode": "chat",
                                          "rules": "short", "clipboard": "", "image": None})
heard, polished, pasted, copied, chords = [], [], [], [], []
fail = [0]
def fake_transcribe(audio, prompt=""):
    heard.append(prompt)
    if fail[0]: fail[0] -= 1; raise ValueError("Simulated failure.")
    return f"part{len(heard)} new paragraph"
def fake_polish(raw, ctx, timeout=8):
    polished.append((raw, ctx["mode"]))
    return "Polished: " + raw
ctl.paste, ctl.copy = pasted.append, copied.append
with patch.object(engine, "transcribe", fake_transcribe), patch.object(engine, "polish", fake_polish), \
     patch.object(win, "foreground", lambda: 999), patch.object(win, "typable", lambda h, own=(): True), \
     patch.object(win, "chord", lambda *k: chords.append(k)):
    ctl.start(); feed(ctl, quiet(.5) + tone(1.2) + quiet(.8))
    QTest.qWait(150)
    assert len(ctl.segs) == 1 and "part1" in ctl.pill.text and ctl.pill.state == "live"   # live words after a pause
    feed(ctl, tone(1.0)); ctl.finish(); wait(ctl)
    assert len(heard) == 2 and heard[1].endswith("part1 new paragraph"), heard           # silence-only chunks never sent
    assert polished[-1] == ("part1 new paragraph part2 new paragraph", "chat"), polished
    assert pasted[-1].startswith("Polished: part1") and ctl.takes[0]["raw"] == "part1\n\npart2", ctl.takes[0]
    assert ctl.takes[0]["how"] == "pasted" and ctl.pill.status.startswith("PASTED · CHAT")
    ctl.swap_raw(); QTest.qWait(250)                                                   # raw swap undoes and repastes
    assert chords[-1] == (win.CTRL, win.KEY_Z) and pasted[-1] == "part1\n\npart2" and ctl.takes[0]["text"] == "part1\n\npart2"

    n = len(heard); ctl.start(); feed(ctl, quiet(2)); ctl.finish()                       # quiet take
    assert ctl.mode == "idle" and len(heard) == n and ctl.pill.status == "TOO QUIET"

    fail[0] = 1; ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl, "error")     # failure, then retry
    assert ctl.pill.state == "error" and "Simulated" in ctl.pill.text
    ctl.retry(); wait(ctl); assert ctl.takes[0]["kind"] == "polished" and len(ctl.takes) == 2

    with patch.object(engine, "polish", lambda *x, **k: (_ for _ in ()).throw(ValueError("boom"))):
        ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl)                        # polish fails -> raw
    assert ctl.takes[0]["kind"] == "raw" and ctl.takes[0]["text"] == ctl.takes[0]["raw"] and ctl.pill.status.startswith("PASTED RAW")

    slow = lambda *x, **k: (time.sleep(1.2), "late")[1]
    with patch.object(engine, "polish", slow), patch.object(engine, "POLISH_TIMEOUT", -1.3):
        ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl)                        # watchdog -> raw
        count = len(ctl.takes); QTest.qWait(1500)
    assert ctl.takes[0]["kind"] == "raw" and len(ctl.takes) == count                      # late answer ignored

    with patch.object(engine, "polish", slow):
        ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl, "busy", 200)
        count = len(ctl.takes); ctl.cancel(); status = ctl.pill.status; QTest.qWait(1600)  # discard during upload
    assert ctl.mode == "idle" and len(ctl.takes) == count and status == "DISCARDED" and ctl.pill.state == "idle"

    with patch.object(win, "typable", lambda h, own=(): False):
        ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl)                        # nowhere to paste -> copy
    assert ctl.takes[0]["how"] == "copied" and copied[-1] == ctl.takes[0]["text"]

    ctl.opt["polish"].setChecked(False); n = len(polished)
    ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl)
    assert len(polished) == n and ctl.takes[0]["kind"] == "raw"
    ctl.opt["polish"].setChecked(True)
print("controller ok")

# ---- real clipboard round trip (restores whatever was there) ----------------
real = lilt.Lilt(hooks=False)
cb = QApplication.clipboard()
before = cb.text()
with patch.object(win, "chord", lambda *k: chords.append(k)):
    real.paste("lilt paste probe")
    QTest.qWait(200)
    assert cb.text() == "lilt paste probe" and lilt.NO_HISTORY in cb.mimeData().formats()
    assert chords[-1] == (win.CTRL, win.KEY_V)
    QTest.qWait(1000)
assert cb.text() == before
print("clipboard ok")

# ---- hotkey and hook --------------------------------------------------------
full = lilt.Lilt(hooks=True)
calls = []
full.toggle = lambda: calls.append(1)
ctypes.windll.user32.PostThreadMessageW(ctypes.windll.kernel32.GetCurrentThreadId(), 0x312, 121, 0)
QTest.qWait(200)
assert full.hot and full.hook.handle and calls == [1], (full.hot, calls)
full.hook.close(); win.user.UnregisterHotKey(None, 121); full.tray.hide()
print("hotkey and hook ok")

# ---- reference renders ------------------------------------------------------
from PyQt5.QtGui import QPixmap, QPainter, QColor
pill = ctl.pill
shots = []
samples = [math.sin(i / 5) * (0.4 + 0.6 * math.sin(i / 23)) for i in range(96)]
for state, status, text in [("idle", "", ""),
                            ("live", "● REC 00:07  ·  CHAT", "tell Priya the report is due on Tuesday, no, Wednesday"),
                            ("busy", "POLISHING  ·  CODE", "tell Priya the report is due on Tuesday, no, Wednesday"),
                            ("done", "PASTED · CHAT · 1.8s", "Tell Priya the report is due on Wednesday."),
                            ("error", "NO SIGNAL  ·  R-CTRL RETRY", "Core42 returned 503. Esc drops it.")]:
    pill.lock = "LOCK" if state == "busy" else ""
    pill.show_state(state, status, text)
    pill.samples, pill.level, pill.phase = samples, .8, 1.1
    pill.e = pill.goal; pill.clock.stop(); pill.place()
    shots.append(pill.grab())
sheet = QPixmap(560, sum(s.height() + 18 for s in shots) + 20)
sheet.fill(QColor("#d9d4cb"))
p = QPainter(sheet)
y = 14
for s in shots:
    p.drawPixmap((560 - s.width()) // 2, y, s); y += s.height() + 18
p.end()
sheet.save(str(ROOT / "preview.png"))
ctl.log.resize(860, 560); ctl.log.refresh(); ctl.log.grab().save(str(ROOT / "result.png"))
print("Passed")
