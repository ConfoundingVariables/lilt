"""Offline checks: no network, and your saved settings are left alone; the microphone is only opened to check it stays
on. Run with Lilt closed: python verify.py"""
import math, time, array, json, os, wave, tempfile, base64
from pathlib import Path
from unittest.mock import patch
import lilt, engine, win
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from PyQt5.QtMultimedia import QAudio
from PyQt5.QtCore import QSettings, Qt

ROOT = Path(__file__).resolve().parent
a = lilt.app()
settings_dir = tempfile.TemporaryDirectory()
lilt.QSettings = lambda *_: QSettings(settings_dir.name + "/lilt.ini", QSettings.IniFormat)
history_dir = tempfile.TemporaryDirectory()  # your take history is left alone too
engine.HISTORY = Path(history_dir.name)

# ---- engine -----------------------------------------------------------------
terms, subs, hints = engine.glossary()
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
    out = engine.polish("fixed text", {"app": "Code.exe", "title": 'lilt.py "draft"', "image": "QUJD",
                                       "mode": "code", "rules": "use backticks"})
assert out == "Fixed text.", out
msgs = sent["body"]["messages"]
assert sent["path"] == "/chat/completions" and sent["body"]["model"] == engine.POLISH_MODEL
assert "<style>use backticks</style>" in msgs[0]["content"] and "Core42" in msgs[0]["content"]
assert [c.get("text") for c in msgs[1]["content"]] == ['<context app="Code.exe" title="lilt.py \'draft\'">', None,
                                                       "</context>\n<transcript>fixed text</transcript>"]
assert msgs[1]["content"][1]["image_url"]["url"].endswith("QUJD") and "<phrases>" not in msgs[0]["content"]
with patch.object(engine, "post", fake_post):
    engine.polish("so tell Priya", {}, phrases="Sotel  Priya")
    assert sent["body"]["messages"][1]["content"][-1]["text"].endswith("<phrases>Sotel  Priya</phrases>\n<transcript>so tell Priya</transcript>")
    assert "<phrases>: " in sent["body"]["messages"][0]["content"]
    engine.polish("so tell Priya", {}, phrases="so tell  Priya")                      # same words: sent once
    assert "<phrases>" not in str(sent["body"]["messages"])
reply = "<output>Pages 5\u20136 \u2013 fast\u2014cheap \u2014 done\u2014</output>"
with patch.object(engine, "post", lambda *a: {"choices": [{"message": {"content": reply}}]}):
    assert engine.polish("pages", {}) == "Pages 5\u20136, fast, cheap, done"         # never an em dash
assert engine.undash("\u2014 one\u2014\ntwo \u2014.") == "one\ntwo."
with tempfile.TemporaryDirectory() as d, patch.object(engine, "post", fake_post):
    g = Path(d) / "glossary.txt"; g.write_text("Lilt ~ Lint, lent\nvista 1=whisper-1\n", encoding="utf-8")
    with patch.object(engine, "glossary_file", lambda: g):
        assert engine.glossary() == (["Lilt", "whisper-1"], [("vista 1", "whisper-1")], [("Lint", "Lilt"), ("lent", "Lilt")])
        assert engine.plain("Lint ran on Vista 1") == "Lint ran on whisper-1"       # a hint never replaces blindly...
        assert engine.whisper_prompt().startswith("Vocabulary: Lilt, whisper-1.")  # ...but teaches Whisper the term
        engine.polish("Lint is ready", {})
        assert '"Lint" may be Lilt; "lent" may be Lilt' in sent["body"]["messages"][0]["content"]  # and tells polish
        g.write_text("Lilt ~ Lint", encoding="utf-8")                                 # the log window's fix row
        assert engine.add_hint(" when ", "Qwen  3.8") == engine.add_hint("when", "Qwen 3.8") == ""
        assert g.read_text(encoding="utf-8") == "Lilt ~ Lint\nQwen 3.8 ~ when\n"       # saved once, on its own line
        assert engine.add_hint("when", " ") and engine.add_hint("a=b", "c") and engine.add_hint("x", "y ~ z")
def corrected(folder, pairs, days_ago=0):
    """Records takes whose cleanup turned each raw into its text, days_ago days back."""
    at = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - days_ago * 86400))
    with patch.object(engine, "HISTORY", Path(folder)):
        for i, (raw, text) in enumerate(pairs): engine.record({"id": f"{at}-{days_ago}{i:02}", "raw": raw, "text": text})
with tempfile.TemporaryDirectory() as d:                                       # what speech recognition keeps mishearing
    g = Path(d) / "glossary.txt"; g.write_text("Inter ~ enter\n", encoding="utf-8")
    corrected(d, [("Askmat again", "ask-matt again"), ("one more Askmat", "One more ask-matt.")], days_ago=8)
    corrected(d, [("keep the skills that ask Matt routes to", "Keep the skills that ask-matt routes to."),
                  ("if I used Askmat today", "If I used Ask-matt today."),
                  ("a roll kind of prompt, not a roll", "A role kind of prompt, not a role."),  # twice in one take
                  ("I prefer enter", "I prefer Inter."), ("set it in enter", "Set it in Inter."),    # in the glossary
                  ("Stemming from what we have", "This should stem from what we have."),           # rewritten
                  ("Stemming from the models", "This should stem from the models."),
                  ("at five", "At 5."), ("by five", "By 5.")])                                     # digits
    with patch.object(engine, "glossary_file", lambda: g), patch.object(engine, "HISTORY", Path(d)):
        assert engine.misheard() == [("ask-matt", ["Askmat", "ask Matt"], 2)], engine.misheard()  # last 7 days only
        assert engine.add_hint("Askmat, ask Matt", "ask-matt") == "" and engine.misheard() == []    # added: not offered again
print("engine ok")

# ---- trigger ----------------------------------------------------------------
class Fake:
    def __init__(self): self.mode, self.calls, self.last, self.always = "idle", [], None, False
    def act(self, fn): fn()
    def __getattr__(self, n):
        if n in ("start", "finish", "abort", "lock", "cancel", "retry", "swap_raw", "dump", "toggle_always"):
            return lambda: self.calls.append(n)
        raise AttributeError(n)
clock = [0.0]
def trig():
    f, later = Fake(), []
    return f, lilt.Trigger(f, later=lambda ms, fn: later.append(fn), now=lambda: clock[0], stale=.9), later
R, D, U = win.RALT, True, False
sent_keys, real_send = [], win.send
real_held, holding = win.is_held, set()  # holding: what Windows believes is down
def fake_send(vk, down, scan=0, ext=False):
    sent_keys.append((vk, down)); (holding.add if down else holding.discard)(vk)
win.send, win.is_held = fake_send, lambda vk: vk in holding
f, t, later = trig()
clock[0] = 0; assert t.key(R, D); f.mode = "live"; clock[0] = .6; assert t.key(R, U)
assert f.calls == ["start", "finish"] and not sent_keys, f.calls     # hold to talk; apps never see a bare Right Alt
f, t, later = trig()
assert t.key(win.LCTRL, D, win.ALTGR_CTRL) and t.key(R, D) and t.key(win.LCTRL, U, win.ALTGR_CTRL) and t.key(R, U)
assert not t.key(win.LCTRL, D, 0x1D) and not t.key(win.LCTRL, U, win.ALTGR_CTRL)  # AltGr's fake Ctrl hidden, real one not
assert not t.key(R, U)                                               # a release whose press we never swallowed reaches apps
f, t, later = trig(); clock[0] = 0
t.key(R, D); f.mode = "live"; clock[0] = 5                           # release lost (lock screen, hook timeout)...
assert not t.key(0x43, D) and f.calls == ["start", "finish"] and not t.down  # ...a later key ends the hold, typed plainly
f, t, later = trig(); clock[0] = 0
t.key(R, D); f.mode = "live"; clock[0] = 5; t.key(R, D)
assert f.calls[:2] == ["start", "finish"] and t.down_at == 5, f.calls  # a fresh press after a lost release is not autorepeat
f, t, later = trig(); clock[0] = 0
clock[0] = 0; t.key(R, D); f.mode = "live"; clock[0] = .1; t.key(R, U); later[0]()
assert f.calls == ["start", "abort"], f.calls                        # lone tap is dropped
f, t, later = trig()
clock[0] = 0; t.key(R, D); f.mode = "live"; clock[0] = .1; t.key(R, U)
clock[0] = .3; t.key(R, D); t.key(R, D); clock[0] = .35; t.key(R, U); later[0]()
clock[0] = 5; t.key(R, D); t.key(R, U)
assert f.calls == ["start", "lock", "finish"], f.calls               # double-tap locks, autorepeat ignored
f, t, later = trig()
t.key(R, D); f.mode = "live"; assert t.key(0x09, D); assert not t.key(0x09, D); assert not t.key(0x09, U); t.key(R, U)
assert f.calls == ["start", "abort"], f.calls                        # Right Alt+Tab is not a take...
assert [k for k in sent_keys if k[0] != win.NO_KEY] == [(R, D), (0x09, D), (R, U)], sent_keys  # ...and reaches the app in order
holding.clear(); sent_keys.clear(); f, t, later = trig(); clock[0] = 0
t.key(R, D); f.mode = "live"; holding.add(R); clock[0] = .6; t.key(R, U)   # hook timed out: Windows saw a press we "swallowed"
assert sent_keys == [(win.NO_KEY, D), (win.NO_KEY, U), (R, U)] and not holding  # it is lifted, without opening a menu
sent_keys.clear(); f, t, later = trig(); clock[0] = 0
t.key(R, D); f.mode = "live"; assert t.key(win.ESC, D); f.mode = "idle"
assert t.key(win.ESC, D) and t.key(win.ESC, U); t.key(R, U)           # Esc held on after cancelling is not Alt+Esc
assert f.calls == ["start", "cancel"] and not sent_keys, (f.calls, sent_keys)
f, t, later = trig(); clock[0] = 0
t.key(R, D); t.key(0x09, D); holding.discard(R); t.key(0x43, D); assert not t.down  # Alt+Tab's release went to an elevated app
holding.clear()
f, t, later = trig(); f.last = {"id": 1}; sent_keys.clear()
t.key(R, D); assert t.key(win.KEY_Z, D); t.key(R, U)
assert f.calls == ["start", "abort", "swap_raw"] and not sent_keys   # Right Alt+Z swaps, Z swallowed, no Alt sent
f, t, later = trig(); f.mode = "live"
assert t.key(win.ESC, D) and t.key(win.ESC, U) and f.calls == ["cancel"]
f.mode = "idle"; assert not t.key(win.ESC, D)
f.mode = "error"; t.key(R, D); t.key(R, U); assert f.calls == ["cancel", "retry"]
f, t, later = trig(); holding.update({win.CTRL, win.ALT})
assert t.key(win.BACKSLASH, D) and f.calls == ["toggle_always"]                  # Ctrl+Alt+\ toggles, unseen by the app
f, t, later = trig(); holding.discard(win.ALT)
t.key(R, D); assert t.key(win.BACKSLASH, D); t.key(R, U)
assert f.calls == ["toggle_always"], f.calls                                     # Ctrl+Right Alt is never a take
holding.clear(); f, t, later = trig(); f.always = True
t.key(R, D); t.key(R, U); assert f.calls == ["dump"]                             # always-on: Right Alt pastes the window...
t.key(R, D); t.key(0x09, D); t.key(0x09, U); t.key(R, U)
assert f.calls == ["dump"] and (0x09, D) in sent_keys                            # ...but Right Alt+Tab only switches windows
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
assert not ctl.on("full") and all(map(ctl.on, ("autopaste", "polish", "live", "screen", "idle")))  # first-run defaults
ctl.opt["full"].setChecked(True)
ctl.mic_ready = lambda: True
ctl.context = lambda: setattr(ctl, "ctx", {"hwnd": 1, "app": "ms-teams.exe", "title": "Chat", "mode": "chat",
                                          "rules": "short", "image": None})
calls, polished, pasted, copied, chords, kept = [], [], [], [], [], []
fail = {"phrase": 0, "full": 0, "hang": 0, "down": 0}
def fake_transcribe(audio, prompt="", timeout=55):
    kind = "full" if audio is ctl.full["audio"] else "phrase"
    calls.append((kind, prompt, len(audio)))
    if fail[kind]: fail[kind] -= 1; raise ValueError(f"Simulated {kind} failure.")
    if fail["down"]: fail["down"] -= 1; raise ConnectionError("Simulated network down.")
    if fail["hang"]: fail["hang"] -= 1; time.sleep(2); return "late"
    if kind == "full": return "whole take new paragraph all words"
    return f"part{sum(c[0] == 'phrase' for c in calls)} new paragraph"
def fake_polish(raw, ctx, timeout=8, phrases=""):
    polished.append((raw, phrases, ctx["mode"]))
    return "Polished: " + raw
def sent(kind): return [c for c in calls if c[0] == kind]
ctl.paste, ctl.copy = pasted.append, copied.append

class Mic:
    def __init__(self, data): self.data = data
    def error(self): return QAudio.NoError
    def readAll(self): d, self.data = self.data, b""; return d
ctl.capture = ctl.stream = Mic(tone(3))
ctl.poll()
assert ctl.ring == tone(3)[-lilt.PREROLL:] and not calls                              # idle: only the last 2 s, in memory
ctl.capture = ctl.stream = None; ctl.ring = bytearray()

with patch.object(engine, "transcribe", fake_transcribe), patch.object(engine, "polish", fake_polish), \
     patch.object(engine, "keep", lambda pcm, name: kept.append(pcm)), patch.object(engine, "warm", lambda: None), \
     patch.object(win, "foreground", lambda: 999), patch.object(win, "typable", lambda h, own=(): True), \
     patch.object(win, "chord", lambda *k: chords.append(k)):
    speech = tone(lilt.PHRASE / 1000 + .2)
    ctl.start(); feed(ctl, quiet(.5) + speech + quiet(.8))
    QTest.qWait(150)
    assert len(ctl.segs) == 1 and "part1" in ctl.pill.text and ctl.pill.state == "live"   # live words after a pause
    feed(ctl, tone(1.0)); ctl.finish(); wait(ctl)
    size = len(quiet(.5) + speech + quiet(.8) + tone(1.0))
    assert len(sent("phrase")) == 2 and sent("phrase")[1][1].endswith("part1 new paragraph"), calls  # silence never sent
    assert len(sent("full")) == 1 and sent("full")[0][2] == 44 + size, calls            # whole take in one extra call
    assert len(kept) == 1 and len(kept[0]) == size                                      # and handed to disk afterwards
    assert polished[-1] == ("whole take new paragraph all words", "part1 new paragraph part2 new paragraph", "chat"), polished
    assert pasted[-1] == "Polished: whole take new paragraph all words" and ctl.takes[0]["raw"] == "whole take\n\nall words"
    assert ctl.takes[0]["how"] == "pasted" and ctl.pill.status.startswith("PASTED · CHAT")
    ctl.swap_raw(); QTest.qWait(250)                                                   # raw swap undoes and repastes
    assert chords[-1] == (win.CTRL, win.KEY_Z) and pasted[-1] == "whole take\n\nall words" == ctl.takes[0]["text"]

    n = len(calls); ctl.ring = bytearray(tone(.8) + quiet(1.2)); ctl.start()             # words just before the key
    assert not ctl.segs and len(calls) == n                                            # pre-roll alone sends nothing...
    ctl.abort(); QTest.qWait(50); assert len(calls) == n and not kept[1:]              # ...so a lone tap stays private
    n = len(sent("phrase")); ctl.ring = bytearray(tone(.8) + quiet(1.2)); ctl.start(); feed(ctl, quiet(.8)); ctl.finish(); wait(ctl)
    assert len(sent("phrase")) == n + 1 and sent("phrase")[-1][2] > 44 + lilt.PREROLL   # pre-roll words become phrase one
    assert sent("full")[-1][2] == 44 + int(2.8 * 32000) and len(kept[-1]) == int(2.8 * 32000)  # full pass starts 2 s early

    n = len(calls); ctl.start(); feed(ctl, quiet(2)); ctl.finish()                       # quiet take
    assert ctl.mode == "idle" and len(calls) == n and ctl.pill.status == "TOO QUIET"
    n = len(calls); ctl.start(); feed(ctl, quiet(.5) + tone(2.5, amp=700)); ctl.finish()  # room noise, someone else talking
    assert ctl.mode == "idle" and len(calls) == n and ctl.pill.status == "TOO QUIET"
    ctl.start(); feed(ctl, quiet(.5) + tone(.3) + quiet(.5)); ctl.finish(); wait(ctl)   # but a one-word answer goes through
    assert ctl.takes[0]["kind"] == "polished" and ctl.takes[0]["audio_s"] == 1.3, ctl.takes[0]
    with patch.object(engine, "transcribe", lambda *a, **k: "Thank you."):
        n = len(polished); ctl.start(); feed(ctl, quiet(.5) + tone(1.5, amp=1300)); ctl.finish(); wait(ctl)
        assert len(polished) == n and ctl.pill.status == "NO WORDS"                    # noise Whisper calls "Thank you."
        ctl.start(); feed(ctl, quiet(.5) + tone(.6)); ctl.finish(); wait(ctl)          # a real one, said into the mic
        assert len(polished) == n + 1 and pasted[-1] == "Polished: Thank you."
    ctl.start(); feed(ctl, tone(1.0) + quiet(.8)); assert not ctl.segs; ctl.abort()      # a short burst and a pause stay whole

    fail["full"] = 1; ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl)        # whole pass fails: phrases as before
    assert polished[-1][0].startswith("part") and polished[-1][1] == "" and ctl.takes[0]["kind"] == "polished"

    fail["phrase"] = 1; ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl)      # a phrase fails: whole pass covers it
    assert polished[-1][0].startswith("whole") and ctl.takes[0]["kind"] == "polished"

    fail.update(phrase=1, full=1); ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl, "error")  # both fail, retry
    assert ctl.pill.state == "error" and "Simulated phrase" in ctl.pill.text
    ctl.retry(); wait(ctl); assert ctl.takes[0]["kind"] == "polished" and polished[-1][0].startswith("part")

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
    assert len(polished) == n and ctl.takes[0]["kind"] == "raw" and ctl.takes[0]["text"] == "whole take\n\nall words"
    ctl.opt["polish"].setChecked(True)

    ctl.opt["full"].setChecked(False); n, k = len(sent("full")), len(kept)               # full pass off (the default)
    ctl.start(); feed(ctl, speech + quiet(.8) + tone(1.0)); ctl.finish(); wait(ctl)
    assert len(sent("full")) == n and len(kept) == k + 1                                # no extra call, audio still kept
    raw, phrases, _ = polished[-1]
    assert raw.count("part") == 2 and phrases == "" and ctl.takes[0]["kind"] == "polished", polished[-1]
    fail["phrase"] = 1; ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl, "error")  # a failed phrase needs Right Alt
    ctl.retry(); wait(ctl); assert ctl.takes[0]["kind"] == "polished" and len(sent("full")) == n
    fail["hang"] = 1; n = len(sent("phrase"))                                           # a request hangs...
    with patch.object(lilt, "RESEND", .2):
        ctl.start(); feed(ctl, tone(1.0)); ctl.finish(); wait(ctl, ms=1500)
    assert len(sent("phrase")) == n + 2 and "late" not in polished[-1][0], polished[-1]  # ...so it is sent again

    class Local:
        ready, sent = True, []
        def send(self, **m): self.sent.append(m)
    ctl.local = local = Local()
    def offline_take():                                                                 # Core42 can't be reached...
        local.sent.clear(); fail["down"] = 1; ctl.start(); feed(ctl, tone(1.0)); ctl.finish()
        for _ in range(100):
            if local.sent: break
            QTest.qWait(20)
        return local.sent[-1]
    req = offline_take(); assert req["op"] == "transcribe" and len(base64.b64decode(req["pcm"])) == len(kept[-1])
    ctl.on_local({"op": "transcribed", "id": req["id"], "text": "log seek is down new paragraph thanks"})
    req = local.sent[-1]; assert req["op"] == "cleanup" and req["raw"].startswith("Logseq")
    ctl.on_local({"op": "cleaned", "id": req["id"], "text": "Logseq is down.\n\nThanks."})  # ...so it is done on this machine
    assert pasted[-1] == "Logseq is down.\n\nThanks." and ctl.takes[0]["kind"] == "offline" and ctl.mode == "idle"
    take = offline_take()["id"]
    with patch.object(lilt, "OFFLINE_WAIT", 0):                                          # cleanup is slow, or still loading...
        ctl.on_local({"op": "transcribed", "id": take, "text": "log seek is down"})
    wait(ctl); ctl.on_local({"op": "cleaned", "id": take, "text": "late"})
    assert ctl.takes[0]["kind"] == "raw" and pasted[-1] == ctl.takes[0]["raw"] == "Logseq is down"  # ...so plain goes in
    take = offline_take()["id"]; ctl.on_local({"op": "transcribed", "id": take, "text": "log seek is up"})
    ctl.on_local({"op": "cleaned", "id": take, "error": "CL_OUT_OF_RESOURCES"})           # cleanup fails...
    assert ctl.mode == "idle" and ctl.takes[0]["kind"] == "raw" and pasted[-1] == "Logseq is up"  # ...so plain goes in at once

    ctl.toggle_always(); assert ctl.always and ctl.pill.always                           # Ctrl+Alt+\
    local.sent.clear()
    with patch.object(lilt, "WINDOW", 32000):
        ctl.capture = ctl.stream = Mic(tone(1.5)); ctl.poll(); ctl.capture = ctl.stream = None
    assert {m["op"] for m in local.sent} == {"audio"} and ctl.window == tone(1.5)[-32000:]  # in memory, transcribed on device
    for start, text in ((0, "too old"), (12000, "log seek notes new paragraph next")):
        ctl.on_local({"op": "segment", "gen": ctl.gen, "start": start, "end": start + 8000, "text": text})
    ctl.on_local({"op": "segment", "gen": ctl.gen - 1, "start": 9000, "end": 9900, "text": "earlier session"})
    k = len(kept); ctl.trigger.key(win.RALT, True); ctl.trigger.key(win.RALT, False)     # Right Alt pastes the window
    assert local.sent[-1] == {"op": "flush", "id": ctl.serial} and ctl.mode == "busy"
    ctl.on_local({"op": "flushed", "id": ctl.serial}); QTest.qWait(50)
    assert pasted[-1] == "Logseq notes\n\nnext" and ctl.takes[0]["kind"] == "window", pasted[-1]
    assert len(kept) == k + 1 and kept[-1] == tone(1.5)[-32000:]                         # and its audio is saved like a take
    ctl.toggle_always(); assert not ctl.always and not ctl.window and not ctl.lines       # off: transcript and audio dropped

with wave.open(str(engine.HISTORY / "old.wav"), "wb") as w: w.setparams((1, 2, 16000, 0, "NONE", "NONE"))
os.utime(engine.HISTORY / "old.wav", (time.time() - 30 * 86400,) * 2)
engine.keep(tone(.5), "take")
with wave.open(str(engine.HISTORY / "take.wav")) as w: assert w.getnframes() == 8000 and w.getframerate() == 16000
assert (engine.HISTORY / "old.wav").exists()                                             # nothing is pruned
lines = [json.loads(l) for l in (engine.HISTORY / "takes.jsonl").read_text(encoding="utf-8").splitlines()]
assert len(lines) >= 10 and lines[-1] == ctl.takes[0] and {"window", "offline", "polished", "raw"} <= {l["kind"] for l in lines}
assert {l["stt"] for l in lines if l["kind"] in ("offline", "window")} == {lilt.LOCAL_STT}
assert {l["cleanup"] for l in lines if l["kind"] == "offline"} == {lilt.LOCAL_CLEANUP}
assert {l["stt"] for l in lines if l["kind"] == "polished"} == {"api.core42.ai/whisper-1"}
assert {l["cleanup"] for l in lines if l["kind"] == "polished"} == {f"api.core42.ai/{engine.POLISH_MODEL}"}
for l in lines:                                                                          # the wait is split by stage
    t = l["timing"]
    assert 0 <= t["speech_s"] and 0 <= t["cleanup_s"] and abs(t["speech_s"] + t["cleanup_s"] - l["secs"]) < .06, l
restarted = lilt.Lilt(hooks=False)                                                       # a restart reloads the log
assert restarted.takes == engine.history(20) == lines[::-1][:20] and restarted.log.list.count() == len(restarted.takes)
assert restarted.last is None                                                            # ...but Right Alt+Z can't swap a past run's take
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

# ---- hook and mic -----------------------------------------------------------
full = lilt.Lilt(hooks=True)
assert full.hook.handle
QTest.qWait(800)
assert full.capture and 0 < len(full.ring) <= lilt.PREROLL, len(full.ring)  # the real mic stays open between takes

# Real Windows input through the hook thread. Unmarked keybd_event stands in for the keyboard; Alt is only ever
# combined with F24 here, so no app in front can open a menu or switch windows.
win.send, win.is_held, win.Hook.skip_injected, F24, MENU = real_send, real_held, False, 0x87, 0x12
def none_held(): return not any(map(win.is_held, win.MODIFIERS))
full.trigger.ctl = Fake()
def key(vk, down, mark=0): win.user.keybd_event(vk, 0, (0 if down else 2) | (1 if vk == R else 0), mark); QTest.qWait(40)
key(R, D); assert not win.is_held(R) and not win.is_held(MENU)                     # Right Alt is swallowed: Windows never holds Alt
key(R, U); assert none_held() and full.trigger.ctl.calls == ["start"]
key(R, D); key(F24, D); assert win.is_held(MENU)                            # Right Alt+key is replayed as a real Alt chord...
key(F24, U); key(R, U); assert none_held()              # ...and released with it
key(R, D, win.MARK); key(F24, D, win.MARK); key(F24, U, win.MARK)   # the hook misses a press (it timed out)...
assert win.is_held(R); key(R, U); assert none_held()          # ...so the release must reach Windows, not stick Alt
key(R, D); key(R, D, win.MARK); assert win.is_held(R)                # a repeat leaks through mid-hold...
key(R, U); assert none_held()                                        # ...and is lifted on release
key(win.LCTRL, D, win.MARK); key(F24, D, win.MARK); key(F24, U, win.MARK)
win.release(*win.MODIFIERS); QTest.qWait(40); assert none_held()  # before Lilt pastes, nothing is left held
full.quit()
print("hook and always-on mic ok")

# ---- reference renders ------------------------------------------------------
from PyQt5.QtGui import QPixmap, QPainter, QColor
pill = ctl.pill
shots = []
samples = [math.sin(i / 5) * (0.4 + 0.6 * math.sin(i / 23)) for i in range(96)]
for state, status, text in [("idle", "", ""), ("always", "", ""),
                            ("live", "● REC 00:07  ·  CHAT", "tell Priya the report is due on Tuesday, no, Wednesday"),
                            ("busy", "POLISHING  ·  CODE", "tell Priya the report is due on Tuesday, no, Wednesday"),
                            ("done", "PASTED · CHAT · 1.8s", "Tell Priya the report is due on Wednesday."),
                            ("error", "NO SIGNAL  ·  R-ALT RETRY", "Core42 returned 503. Esc drops it.")]:
    pill.lock, pill.always = "LOCK" if state == "busy" else "", state == "always"
    pill.show_state("idle" if state == "always" else state, status, text)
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
with tempfile.TemporaryDirectory() as d:                                       # the log offers what it keeps mishearing
    g = Path(d) / "glossary.txt"; g.write_text("Lilt\n", encoding="utf-8")
    corrected(d, [("ask Matt routes", "ask-matt routes"), ("used Askmat", "Used ask-matt."),
                  ("when 3.8 flash", "Qwen 3.8 Flash"), ("the when model", "The Qwen model.")])
    with patch.object(engine, "glossary_file", lambda: g), patch.object(engine, "HISTORY", Path(d)):
        ctl.log.setAttribute(Qt.WA_DontShowOnScreen); ctl.log.show()                  # worked out as the window opens
        offer = 'Lilt heard <span style="color:#f2e6d4">{}</span> as {} in 2 takes this week.'
        assert ctl.log.status.text().startswith(offer.format("Qwen", "“when”")), ctl.log.status.text()
        assert ctl.log.status.text().endswith('>Add</a>&nbsp;·&nbsp;<a href="skip" style="color:#ffb54a;text-decoration:none">Skip</a>')
        ctl.log.status.linkActivated.emit("skip")                                      # skipped, then the next word
        assert ctl.log.status.text().startswith("Skipped Qwen. " + offer.format("ask-matt", "“Askmat” and “ask Matt”"))
        ctl.log.status.linkActivated.emit("add")
        assert g.read_text(encoding="utf-8") == "Lilt\nask-matt ~ Askmat, ask Matt\n" and ctl.log.status.text() == "Added ask-matt."
        ctl.log.refresh()
        assert ctl.log.status.text() == lilt.HINT                                      # a skipped word stays skipped
        ctl.log.hide()
ctl.log.refresh()
with tempfile.TemporaryDirectory() as d:
    g = Path(d) / "glossary.txt"; g.write_text("Lilt\n", encoding="utf-8")
    with patch.object(engine, "glossary_file", lambda: g):
        cur = ctl.log.raw.textCursor(); cur.setPosition(0); cur.setPosition(5, cur.KeepAnchor); ctl.log.raw.setTextCursor(cur)
        word = ctl.log.raw.toPlainText()[:5].strip()
        assert word and ctl.log.heard.text() == word                                     # selecting a word fills the field
        ctl.log.term.setText("Baton"); ctl.log.term.returnPressed.emit()
        assert g.read_text(encoding="utf-8") == f"Lilt\nBaton ~ {word}\n" and not ctl.log.heard.text()
        assert ctl.log.status.text() == f"Added Baton for {word}"
ctl.log.grab().save(str(ROOT / "result.png"))
print("Passed")
