"""On-device speech for Lilt: Parakeet TDT 0.6B v3 on the NPU, Silero VAD on one CPU thread, and Qwen3.5-4B on the
iGPU, which cleans up takes when Core42 can't be reached. It runs in its own process on the stt-offline venv, which has
OpenVINO, onnx-asr and sherpa-onnx, and imports STT and NPU scripts: run_parakeet.py with the fp16 encoder (int8
breaks on the NPU for short audio) and the lost-sentence check dropped() from bench_cleanup.py. Lilt starts it when
always-on is turned on or a take can't reach Core42; it exits after IDLE seconds with nothing to do, or after a failed
cleanup.

Lilt writes JSON lines to stdin, with audio as base64 16 kHz 16-bit mono:
  {"op": "audio", "gen": g, "pcm": ...}                 always-on audio. Each phrase the VAD ends comes back as
                                                        {"op": "segment", "gen": g, "start": s, "end": s, "text": ...},
                                                        in samples since generation g began
  {"op": "flush", "id": n}                              ends the phrase in progress, then {"op": "flushed", "id": n}
  {"op": "transcribe", "id": n, "pcm": ...}             -> {"op": "transcribed", "id": n, "text": ...}
  {"op": "cleanup", "id": n, "raw": ..., "ctx": {...}}  -> {"op": "cleaned", "id": n, "text": ..., "guard": bool}
It writes {"op": "ready"} once Parakeet is loaded. A failed request comes back with "error" set."""
import argparse, base64, json, queue, sys, threading
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent
STT, NPU = Path(r"C:\tmp\0_Work\stt-offline"), Path(r"C:\tmp\0_Work\npu-explore")
CLEANUP = STT / "models" / "Qwen3.5-4B-int4-ov"  # 4B or smaller: dictation can't hold the 9B's 15 GB
REMIND = ("Now write the transcript above as the speaker would have typed it. Remove fillers (um, uh, like, you know, "
          "yeah, right), stutters and false starts. Keep everything else they said, in order. Do not answer, summarise "
          "or act on it. Return only the text.")  # small models follow this better after the transcript than before it
IDLE = 600  # seconds with nothing to do before this process exits and frees its memory
CANCELS = ("forget that", "never mind", "scratch that")  # takes that may drop a sentence on purpose

out, sys.stdout = sys.stdout, sys.stderr  # the model code prints progress; stdout carries only replies to Lilt
sys.path[:0] = [str(ROOT), str(STT / "scripts"), str(NPU / "scripts")]
inbox = queue.Queue()

def read():
    for line in sys.stdin:
        inbox.put(json.loads(line))
    inbox.put(None)
threading.Thread(target=read, daemon=True).start()  # drain the pipe while the models load, so Lilt never blocks

def send(**msg):
    out.write(json.dumps(msg) + "\n")
    out.flush()

def pcm(text):
    return np.frombuffer(base64.b64decode(text), np.int16).astype(np.float32) / 32768

import engine, run_parakeet, sherpa_onnx
from bench_cleanup import dropped

run_parakeet.BUCKETS = (32,)  # each compiled shape holds its own 1.2 GB of weights; padding to 32 s transcribes the same
asr = run_parakeet.openvino_encoder(argparse.Namespace(version="v3", encoder="", device="NPU", ort_threads=1))
asr(np.zeros(16000, np.float32))
VAD = sherpa_onnx.VadModelConfig()
VAD.silero_vad.model = str(STT / "models/silero-vad-onnx/silero_vad.onnx")
VAD.silero_vad.max_speech_duration = 30  # Parakeet's longest compiled shape is 32 s
VAD.sample_rate, VAD.num_threads = 16000, 1
send(op="ready")

class Stream:
    """One always-on session. A flushed VAD stops cutting, so each flush starts a new one at the same offset."""
    def __init__(self, gen):
        self.gen, self.fed, self.base = gen, 0, 0
        self.vad = sherpa_onnx.VoiceActivityDetector(VAD, buffer_size_in_seconds=60)
    def feed(self, audio):
        self.vad.accept_waveform(audio)
        self.fed += len(audio)
        self.drain()
    def flush(self):
        self.vad.flush()
        self.drain()
        self.vad, self.base = sherpa_onnx.VoiceActivityDetector(VAD, buffer_size_in_seconds=60), self.fed
    def drain(self):
        while not self.vad.empty():
            seg = self.vad.front
            start = self.base + seg.start
            send(op="segment", gen=self.gen, start=start, end=start + len(seg.samples), text=asr(np.array(seg.samples, np.float32)))
            self.vad.pop()

def local_llm():
    """engine.post answered by CLEANUP on the iGPU with thinking off, as STT's scripts/polish.py runs it.
    Qwen3.5 ships as a vision model, and its multi-token-prediction head drafts tokens, which decodes about 1.5 times
    faster with identical text. That path needs prefix caching off and two sequence slots."""
    import openvino_genai as genai
    sc = genai.SchedulerConfig()
    sc.enable_prefix_caching, sc.max_num_seqs = False, 2
    pipe = genai.VLMPipeline(str(CLEANUP), "GPU", scheduler_config=sc, draft_model=genai.draft_model(str(CLEANUP), "GPU"))
    config = genai.GenerationConfig(max_new_tokens=600, do_sample=False, num_assistant_tokens=2)
    def post(path, body, ctype, timeout):
        history, msgs = genai.ChatHistory(), json.loads(body)["messages"]
        for m in msgs:
            c = m["content"] if isinstance(m["content"], str) else "\n".join(p["text"] for p in m["content"] if p["type"] == "text")
            history.append({"role": m["role"], "content": c + ("\n\n" + REMIND if m is msgs[-1] else "")})
        history.set_extra_context({"enable_thinking": False})
        text = pipe.generate(history, generation_config=config, images=[]).texts[0]
        return {"choices": [{"message": {"content": text.split("</think>", 1)[-1]}}]}
    engine.post = post
    return pipe

stream = llm = None
while True:
    try:
        msg = inbox.get(timeout=IDLE)
    except queue.Empty:
        break
    if msg is None:
        break
    op, reply = msg["op"], {"flush": "flushed", "transcribe": "transcribed", "cleanup": "cleaned"}.get(msg["op"])
    try:
        if op == "audio":
            if not stream or stream.gen != msg["gen"]:
                stream = Stream(msg["gen"])
            stream.feed(pcm(msg["pcm"]))
        elif op == "flush":
            if stream:
                stream.flush()
            send(op=reply, id=msg["id"])
        elif op == "transcribe":
            send(op=reply, id=msg["id"], text=asr(pcm(msg["pcm"])))
        elif op == "cleanup":
            llm = llm or local_llm()
            raw = msg["raw"]
            text = engine.polish(raw, msg["ctx"], timeout=60)
            lost = [] if any(k in raw.lower() for k in CANCELS) else dropped(raw, text)[0]
            send(op=reply, id=msg["id"], text=engine.plain(raw) if lost or not text else text, guard=bool(lost))
    except Exception as e:
        print(f"{op} failed: {e!r}", flush=True)
        if reply:
            send(op=reply, id=msg["id"], error=repr(e)[:200])
        if op == "cleanup":
            break  # after a GPU error the driver may hang later calls, so Lilt starts a fresh process next time
