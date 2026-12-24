# Lilt

Voice typing for Windows that writes what you meant into the app you're using. Open Lilt.lnk, or run `python lilt.py` with the Anaconda Python and PyQt5. Lilt lives in the tray and as a thin amber bar at the bottom of the screen.

## Talking

- **Hold Right Alt** and speak. Release to finish. Your first words are never clipped: the take starts with the 2 seconds before you pressed the key.
- **Double-tap Right Alt** to lock recording on for long dictation. Tap once more to finish.
- **Esc** discards the take. Before release nothing is sent. After release Lilt ignores the result but cannot recall the upload.
- **Right Alt + Z** right after a paste undoes it and pastes Whisper's raw version instead.
- A short tap is not a take. Right Alt with another key, such as Right Alt + Tab, works as a normal Alt shortcut. Right Alt alone never reaches the app, so it cannot open a menu bar.

While you talk, the display shows what Whisper heard after each pause, so you can see when to spell something out ("Smit, S M I T"). On release, GPT-4.1 rewrites those phrases as you meant them: it drops fillers, applies "no wait" corrections and makes lists. It uses the app's style and context, then pastes into the field you were typing in. Your clipboard is restored afterwards, and the pasted text stays out of Windows clipboard history. If nothing can take a paste, Lilt copies the text instead and the display says COPIED. If polish fails or takes over 8 seconds, the raw text goes in and the display says RAW. If a phrase could not be transcribed, the display says NO SIGNAL: press Right Alt to retry it, or Esc to drop the take.

**Transcribe the whole take again** (tray, pill menu or log; off by default) sends the full recording to Whisper once more on release, and GPT-4.1 reconciles it with the phrases. It can recover words lost at the pauses, but you wait for the extra call.

## What goes to Core42

- Each phrase of audio goes to `whisper-1`, with your glossary as a hint. With "Transcribe the whole take again" on, the whole take goes once more on release. Core42 offers no other transcription model.
- One `gpt-4.1` request per take carries the transcript (both, with that option on), the app name and window title, and your clipboard text. It also carries a screenshot of the front window, unless you turn off SCR by clicking the tag on the pill, from the tray, or in the log. The screenshot is never written to disk.

Use Lilt only where that's approved. The microphone stays open while Lilt runs, so Windows shows it in use. Between takes Lilt holds only the last 2 seconds, in memory, and never saves or sends it. Each take's audio is written to `recordings/` after it is transcribed and deleted after 7 days. Take text stays in memory, up to the last 20, and disappears when you quit.

## Making it yours

- **glossary.txt**: one term per line (names, acronyms, jargon). `heard=preferred` lines always force a fix before polish. `term ~ heard, heard` lines suggest one: polish writes the term only when the context fits, so use this when the heard word is also a real word (`Lilt ~ Lint`).
- **modes.txt**: the style per app, chosen by process name. It covers code editors, terminals, chat and a default. Edit the rules in plain English.
- **Log** (double-click the pill, or the tray icon): shows recent takes, raw versus polished, copy buttons, settings and idle bar opacity. Drag the pill to move it.

## Tests

- `python verify.py` runs offline with no network. It opens the microphone only to check that it stays on. Close Lilt first so two copies don't both react to Right Alt. It refreshes preview.png and result.png.
- `powershell -File test-speech.ps1` synthesises a sample and runs `live.py` through the real Whisper and GPT-4.1. It uses paid quota.
