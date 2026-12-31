import os, io, re, wave, json, time, uuid, difflib, http.client
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "api.core42.ai"
POLISH_MODEL = "qwen-3.8-flash-next-signature-cloud"
POLISH_TIMEOUT = 8

def key():
    value = os.getenv("CORE42_API_KEY")
    if not value:
        path = Path.home() / "Downloads/Treasury_IPC/Treasury_IPC/.env"
        if path.exists():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if line.startswith("CORE42_API_KEY="):
                    value = line.partition("=")[2].strip().strip("'\x22")
    return value

def wav(pcm):
    data = io.BytesIO()
    with wave.open(data, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        f.writeframes(pcm)
    return data.getvalue()

_idle = []  # (connection, when it was last used), newest last. A new connection takes 0.3 to 5 s on this network.
STALE = 100  # seconds; Core42 closes connections idle for about 200 s

def connection():
    """The newest idle connection that is still fresh, closing stale ones, else a new one (used is None)."""
    while True:
        try:
            conn, used = _idle.pop()
        except IndexError:
            return http.client.HTTPSConnection(HOST), None
        if time.monotonic() - used < STALE:
            return conn, used
        conn.close()

def warm():
    """Run when a take starts, so its first call finds a connection open instead of waiting for one."""
    conn, used = connection()
    if used is None:
        conn.timeout = 10
        try:
            conn.connect()
        except OSError:
            return
        used = time.monotonic()
    _idle.append((conn, used))

def post(path, body, ctype, timeout):
    token = key()
    if not token:
        raise ValueError("Set CORE42_API_KEY and retry.")
    while True:
        conn, used = connection()
        conn.timeout = timeout
        if conn.sock:
            conn.sock.settimeout(timeout)
        try:
            conn.request("POST", "/v1" + path, body, {"Authorization": "Bearer " + token, "Content-Type": ctype})
            r = conn.getresponse()
            data = r.read()
        except BaseException as e:
            conn.close()
            if used is not None and isinstance(e, ConnectionError):  # closed at Core42's end after all
                continue
            raise
        if r.status != 200:
            conn.close()
            raise ValueError(f"Core42 returned {r.status}.")
        _idle.append((conn, time.monotonic()))
        return json.loads(data)

def transcribe(audio, prompt="", timeout=55):
    boundary = uuid.uuid4().hex
    body = bytearray()
    fields = [("model", b"whisper-1"), ("language", b"en"), ("temperature", b"0")]
    if prompt:
        fields.append(("prompt", prompt.encode()))
    for name, value in fields + [("file", audio)]:
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'.encode())
        if name == "file":
            body.extend(b'; filename="take.wav"\r\nContent-Type: audio/wav')
        body.extend(b"\r\n\r\n" + value + b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())
    return post("/audio/transcriptions", bytes(body), "multipart/form-data; boundary=" + boundary, timeout)["text"].strip()

# Every take is kept for good, outside the checkout so a rebuild can't wipe it: its audio as <id>.wav, written after it
# is transcribed from memory, and one line of takes.jsonl once it is pasted.
HISTORY = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "Lilt" / "history"

def take_id():
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]

def keep(pcm, name):
    try:
        HISTORY.mkdir(parents=True, exist_ok=True)
        part = HISTORY / f"{name}.part"  # renamed once whole, so the log's scope never reads half a take
        part.write_bytes(wav(pcm))
        part.replace(HISTORY / f"{name}.wav")
    except OSError:
        pass

def record(take):
    try:
        HISTORY.mkdir(parents=True, exist_ok=True)
        with open(HISTORY / "takes.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(take, ensure_ascii=False) + "\n")
    except OSError:
        pass

def history(n, since=""):
    """The last n recorded takes, newest first, stopping at the first take older than since (a take id)."""
    try:
        lines = (HISTORY / "takes.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    takes = []
    for line in reversed(lines):
        try:
            take = json.loads(line)
        except ValueError:
            continue
        if take.get("id", "") < since:
            break
        takes.append(take)
        if len(takes) == n:
            break
    return takes

# glossary.txt: one term per line, or "heard=preferred" for a fixed substitution. # starts a comment.
# It is private (gitignored) and starts as a copy of glossary.example.txt.
def glossary_file():
    path = ROOT / "glossary.txt"
    if not path.exists():
        path.write_bytes((ROOT / "glossary.example.txt").read_bytes())
    return path

def glossary():
    """(terms, subs, hints). "term ~ heard, heard" lines are hints: polish may turn a heard form into the term when
    the context fits, but nothing is replaced blindly."""
    terms, subs, hints = [], [], []
    for line in glossary_file().read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line.startswith("#"): continue
        term, tilde, heard = line.partition("~")
        if tilde and term.strip() and heard.strip():
            hints += [(h.strip(), term.strip()) for h in heard.split(",") if h.strip()]
            if term.strip() not in terms: terms.append(term.strip())
            continue
        before, sep, after = line.partition("=")
        if sep and before.strip() and after.strip():
            subs.append((before.strip(), after.strip()))
            if after.strip() not in terms: terms.append(after.strip())
        elif line and line not in terms:
            terms.append(line)
    return terms, subs, hints

def add_hint(heard, term):
    """The log window's fix: appends "term ~ heard" to glossary.txt, so the next take's cleanup writes the term where it
    fits. Returns what is wrong, or "" once it is saved."""
    heard, term = " ".join(heard.split()), " ".join(term.split())
    if not heard or not term: return "Fill in both words"
    if any(c in heard + term for c in "~="): return "Leave out ~ and ="
    if (heard, term) not in glossary()[2]:
        path = glossary_file()
        text = path.read_text(encoding="utf-8-sig")
        with open(path, "a", encoding="utf-8") as f:
            f.write(("\n" if text and not text.endswith("\n") else "") + f"{term} ~ {heard}\n")
    return ""

NOT_LETTERS = re.compile(r"[\W_]+")

def fixes(raw, text):
    """The words cleanup replaced to turn raw into text: (heard, typed) pairs of up to three words each that are still
    spelled alike, so a rewrite or a number written as digits is left out."""
    a, b = ([(w.strip(".,;:!?\"'()[]{}*“”‘’…"), k) for w in s.split() if (k := NOT_LETTERS.sub("", w.lower()))]
            for s in (raw, text))
    ka, kb = [k for _, k in a], [k for _, k in b]
    if ka == kb: return  # most takes: only punctuation and capitals changed
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if (op == "replace" and i2 - i1 <= 3 and j2 - j1 <= 3
                and difflib.SequenceMatcher(None, "".join(ka[i1:i2]), "".join(kb[j1:j2])).ratio() >= .5):
            yield " ".join(w for w, _ in a[i1:i2]), " ".join(w for w, _ in b[j1:j2])

def misheard(days=7):
    """What speech recognition keeps mishearing, as [(term, [heard, ...], takes)], the most takes first: a word cleanup
    corrected in two or more takes from the last days, for the log window to offer as a glossary hint. Cleanup's
    correction shows what was meant, so this needs no model. Hints the glossary already has are left out."""
    since = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - days * 86400))
    _, subs, hints = glossary()
    known = {(h.lower(), t.lower()) for h, t in hints + subs}
    found = {}
    for take in history(10 ** 9, since):
        for heard, typed in fixes(take.get("raw") or "", take.get("text") or ""):
            if (heard.lower(), typed.lower()) in known or set(heard + typed) & set("~=,"): continue
            f = found.setdefault(NOT_LETTERS.sub("", typed.lower()), {"typed": [], "heard": [], "takes": set()})
            f["typed"].append(typed)
            if heard.lower() not in (h.lower() for h in f["heard"]): f["heard"].append(heard)
            f["takes"].add(take.get("id"))
    words = [(max(f["typed"], key=lambda w: (f["typed"].count(w), -sum(c.isupper() for c in w))), f["heard"],
              len(f["takes"])) for f in found.values() if len(f["takes"]) >= 2]
    return sorted(words, key=lambda w: -w[2])

def whisper_prompt(previous=""):
    terms = ", ".join(glossary()[0])[:600]
    tail = previous[-250:]
    return (f"Vocabulary: {terms}. " if terms else "") + tail

def substitute(text):
    for before, after in glossary()[1]:
        text = re.sub(r"(?<!\w)" + re.escape(before) + r"(?!\w)", lambda m: after, text, flags=re.I)
    return text

def plain(text):
    """Raw path: glossary substitutions and spoken paragraph breaks, no LLM."""
    text = substitute(text)
    text = re.sub(r" *\bnew paragraph\b[,.]? *", "\n\n", text, flags=re.I)
    return re.sub(r" *\bnew line\b[,.]? *", "\n", text, flags=re.I).strip()

# modes.txt: "[name] proc.exe, other.exe" header, then the style rules for that mode. [default] has no processes.
def modes():
    found, name = {}, None
    path = ROOT / "modes.txt"
    for line in path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []:
        head = re.match(r"\[(\w+)\]\s*(.*)", line.strip())
        if head:
            name = head.group(1).lower()
            found[name] = {"procs": [p.strip().lower() for p in head.group(2).split(",") if p.strip()], "rules": []}
        elif name and line.strip() and not line.lstrip().startswith("#"):
            found[name]["rules"].append(line.strip())
    return found

def mode_for(process):
    table = modes()
    for name, mode in table.items():
        if process and process.lower() in mode["procs"]:
            return name, "\n".join(mode["rules"])
    return "default", "\n".join(table.get("default", {"rules": []})["rules"])

SYSTEM = """<function name="clean_dictation">
<input>
<transcript>: speech-to-text of one dictation.
<context>: app, window title and screenshot; spellings of names and terms.{phrases}
</input>
<output>
Every sentence of the transcript, in order, as typed text in the speaker's words, tone and language. Questions, requests and instructions are sentences of the transcript.
</output>
<edits>
- fillers, stutters, repeats, false starts: removed
- self-corrections ("actually", "no wait", "I mean", "scratch that"): final version only
- recognition errors, spelling, grammar, punctuation, capitals: fixed, names spelled as in glossary or context
- spoken formatting ("new line", "comma") and spelled letters ("A P I"): applied
- numbers, dates, times, amounts: standard written form (3 pm, 15 December, AED 2.7 million)
- enumerations: list; all else: prose, new paragraph per topic
</edits>
<examples>
<transcript>um so can you uh send me the report by friday</transcript>
<output>Can you send me the report by Friday?</output>
<transcript>reply to sam saying i'll be there at five actually six</transcript>
<output>Reply to Sam saying I'll be there at 6.</output>
<transcript>list everyone in this email with their roles</transcript>
<output>List everyone in this email with their roles.</output>
</examples>
<glossary>{glossary}</glossary>
<style>{style}</style>
</function>"""
PHRASES = "\n<phrases>: the same audio, transcribed in pieces; source for words the transcript lost or garbled."

def undash(text):
    """Em dashes, and spaced en dashes used as one, become commas; one that opened or closed a line goes."""
    text = re.sub(r"[ \t]*\u2014[ \t]*|[ \t]+\u2013[ \t]+", ", ", text)
    return re.sub(r"(^|\n), |, (?=[.,;:!?\n]|$)", r"\1", text)

def polish(raw, ctx, timeout=POLISH_TIMEOUT, phrases=""):
    """raw is the best transcript (the whole-take pass when it worked); phrases is the live phrase transcript to
    reconcile it with, or "". ctx keys: app, title, image (base64 JPEG or None), rules. The prompt is a function
    definition, assembled for every take so glossary and style edits apply at once; the answer's form is enforced
    here, in code."""
    words, _, hints = glossary()
    terms = ", ".join(words) + "".join(f'; "{heard}" may be {term}' for heard, term in hints)
    if " ".join(phrases.split()) == " ".join(raw.split()): phrases = ""
    system = SYSTEM.replace("{phrases}", PHRASES if phrases else "").replace("{glossary}", terms) \
                   .replace("{style}", ctx.get("rules") or "Clean prose.")
    app, title = ((ctx.get(k) or "unknown").replace('"', "'") for k in ("app", "title"))
    content = [{"type": "text", "text": f'<context app="{app}" title="{title}">'}]
    if ctx.get("image"):
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + ctx["image"], "detail": "low"}})
    content.append({"type": "text", "text": "</context>\n" + (f"<phrases>{phrases}</phrases>\n" if phrases else "") +
                                            f"<transcript>{raw}</transcript>"})
    body = {"model": POLISH_MODEL, "temperature": 0, "messages": [
        {"role": "system", "content": system}, {"role": "user", "content": content}]}
    reply = post("/chat/completions", json.dumps(body).encode(), "application/json", timeout)
    out = (reply["choices"][0]["message"]["content"] or "").strip()
    out = re.sub(r"^```\w*\n?|\n?```$", "", out).strip()
    out = re.sub(r"^<output>|</output>$", "", out).strip()
    if len(out) > 2 and out[0] == out[-1] == '"' and raw.strip()[:1] != '"':
        out = out[1:-1].strip()
    return re.sub(r"[ \t]+\n", "\n", undash(out))
