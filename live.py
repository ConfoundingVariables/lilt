"""Paid integration check: sample.wav through the real pipeline (Whisper + GPT-4.1), with paste stubbed out."""
import wave, time
import lilt, engine, win
from unittest.mock import patch
from PyQt5.QtTest import QTest

a = lilt.app()
ctl = lilt.Lilt(hooks=False)
ctl.act = lambda fn: fn()
ctl.mic_ready = lambda: True
out = []
ctl.paste = ctl.copy = out.append
timing = {}
real_polish = engine.polish
def timed_polish(*args, **kw):
    start = time.monotonic()
    try: return real_polish(*args, **kw)
    finally: timing["polish"] = time.monotonic() - start
engine.polish = timed_polish
with wave.open("sample.wav") as f:
    pcm = f.readframes(f.getnframes())
for app, title in [("ms-teams.exe", "Chat | Priya | Microsoft Teams"), ("Code.exe", "lilt.py - Lilt - Visual Studio Code")]:
    name, rules = engine.mode_for(app)
    ctl.context = lambda: setattr(ctl, "ctx", {"hwnd": 1, "app": app, "title": title, "mode": name, "rules": rules,
                                              "clipboard": "", "image": None})
    with patch.object(win, "foreground", lambda: 999), patch.object(win, "typable", lambda h, own=(): True):
        ctl.start()
        start = time.monotonic()
        for i in range(0, len(pcm), 960):  # real time: 30 ms of audio every 30 ms
            ctl.consume(pcm[i:i + 960])
            QTest.qWait(max(0, int((start + (i + 960) / 32000 - time.monotonic()) * 1000)))
        print(f"\n[{name}] live segments before release: {len(ctl.segs)}")
        ctl.finish()
        segs = ctl.segs
        for _ in range(600):
            if ctl.mode in ("idle", "error"): break
            QTest.qWait(50)
    take = ctl.takes[0] if ctl.mode == "idle" and ctl.takes else None
    phrases = " | ".join(s["text"] or "" for s in segs)
    assert take, f"take failed: {ctl.mode} {[s['err'] for s in ctl.segs]}"
    print("PHRASES: ", phrases)
    print("RAW:     ", take["raw"])
    print("POLISHED:", take["kind"], f"{take['secs']}s after release, of which polish {timing['polish']:.1f}s")
    print(take["text"])
    t = take["text"].lower()
    assert take["kind"] == "polished" and "wednesday" in t and "tuesday" not in t and "api" in t
print("\nLive passed")
