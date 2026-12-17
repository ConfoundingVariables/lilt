# Lilt

Voice typing for Windows that writes what you meant into the app you're using. Open Lilt.lnk, or run `python lilt.py` with the Anaconda Python and PyQt5. Lilt lives in the tray and as a thin amber bar at the bottom of the screen.

## Talking

- **Hold Right Ctrl** and speak. Release to finish.
- **Double-tap Right Ctrl** to lock recording on for long dictation. Tap once more to finish. **Ctrl + Alt + Space** also toggles.
- **Esc** discards the take. Before release nothing is sent. After release Lilt ignores the result but cannot recall the upload.
- **Right Ctrl + Z** right after a paste undoes it and pastes Whisper's raw version instead.
- A short tap, or Right Ctrl used with another key such as Right Ctrl + C, is not a take.

While you talk, the display shows what Whisper heard after each pause, so you can see when to spell something out ("Smit, S M I T"). On release, GPT-4.1 rewrites it as you meant it: it drops fillers, applies "no wait" corrections and makes lists. It uses the app's style and context, then pastes into the field you were typing in. Your clipboard is restored afterwards, and the pasted text stays out of Windows clipboard history. If nothing can take a paste, Lilt copies the text instead and the display says COPIED. If polish fails or takes over 8 seconds, the raw text goes in and the display says RAW.

## What goes to Core42

- Each phrase of audio goes to `whisper-1`, with your glossary as a hint.
- One `gpt-4.1` request per take carries the transcript, the app name and window title, and your clipboard text. It also carries a screenshot of the front window, unless you turn off SCR by clicking the tag on the pill, from the tray, or in the log. The screenshot is never written to disk.

Use Lilt only where that's approved. The microphone runs only during a take. Takes stay in memory, up to the last 20, and disappear when you quit.

## Making it yours

- **glossary.txt**: one term per line (names, acronyms, jargon). `heard=preferred` lines force a fix before polish.
- **modes.txt**: the style per app, chosen by process name. It covers code editors, terminals, chat and a default. Edit the rules in plain English.
- **Log** (double-click the pill, or the tray icon): shows recent takes, raw versus polished, copy buttons, settings and idle bar opacity. Drag the pill to move it.

## Tests

- `python verify.py` runs offline with no network or microphone. Close Lilt first so the shortcut is free. It refreshes preview.png and result.png.
- `powershell -File test-speech.ps1` synthesises a sample and runs `live.py` through the real Whisper and GPT-4.1. It uses paid quota.
