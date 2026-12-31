# Lilt

<p align="center"><img src="docs/window.png" alt="The log window, showing a take as it was pasted and as it was heard" width="960"></p>
<p align="center"><img src="docs/pill.png" alt="The bar at the bottom of the screen while Lilt listens" width="488"></p>

Lilt is voice typing for Windows. You hold a key, say what you want to write, and let go. A moment later, the text appears in whatever app you were typing in, written the way you meant it rather than word for word.

To start it, open Lilt.lnk, or run `python lilt.py` with Anaconda's Python and PyQt5. It sits in the tray and as a thin amber bar at the bottom of the screen. Hold Right Alt to talk.

## How it works

The microphone stays open while Lilt runs, but Lilt only ever keeps the last two seconds in memory. When you press the key, those two seconds go at the front of the take, so your first word never gets cut off.

While you talk, Lilt sends your speech to Whisper in short pieces, cutting at natural pauses, and shows you what it heard. That way you can spot a misheard name and spell it out while you're still talking.

When you let go, Qwen 3.8 Flash takes those pieces and turns them into the text you meant. It drops the ums, follows corrections like "no wait, I meant Thursday", turns spoken lists into real lists, and matches the style of the app you're in. It also looks at the window title and a screenshot of the window, so it can spell names that are on screen. Then Lilt pastes the result and puts your clipboard back the way it was.

If something goes wrong, you still get your words. If the cleanup is slow or fails, the plain transcript goes in instead. If nothing can accept a paste, the text is copied for you. If Lilt can't reach the internet at all, it does everything on the laptop instead. Parakeet, running in the same speech engine as the Hex app, turns speech into text on the laptop's graphics chip. Then Stream-1, a small model built for cleaning up dictation, tidies the text on the same chip. Offline speech recognition understands English only. A 12-second take appears about one second after you let go, and a 30-second take in about two. Both models together use about 3 GB of memory, which is freed after ten idle minutes. Offline cleanup doesn't know about app styles, and the first take after the offline models start goes in plain, about seven seconds after you let go, while they load. Across 78 of your takes, offline speech recognition differs from the online Whisper transcript in about 5 words in 100, against 7 for the NPU model it replaced.

## What it uses

- Whisper and Qwen 3.8 Flash when you're online, through any OpenAI-compatible API.
- Parakeet and Stream-1 on the graphics chip when you're offline, or in always-on mode. Nothing leaves the machine then.
- A history of every take, its audio and its text, kept in `%LOCALAPPDATA%\Lilt\history` so a fresh checkout can't wipe it. The log window reloads the latest takes from there.
- `glossary.txt` for names and terms to spell right, and `modes.txt` for how text should look in each app, both in plain English. To teach Lilt a word it keeps mishearing, type what it heard and what it should be under the transcript in the log window. When the cleanup has had to correct the same word in two takes within a week, the log window offers to add it for you.

## Files

```
lilt.py    the app: the Right Alt trigger, recording, the take from start to paste, and the log window
engine.py  talks to the online models: transcription, cleanup, the glossary, app styles, and the take history
local.py   the offline helper: Parakeet speech recognition, always-on listening, and Stream-1 cleanup
win.py     Windows plumbing: the keyboard hook, pasting, screenshots, and finding the app in front
pill.py    the amber bar: live words, the sound trace, status, and the idle line
```
