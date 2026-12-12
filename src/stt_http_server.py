# -*- coding: utf-8 -*-
"""Local STT HTTP server (faster-whisper GPU).

- input: raw PCM16 16kHz mono (POST /transcribe) or multipart WAV (/v1/audio/transcriptions)
- output: {"text": "..."}
"""
import cgi
import io
import json
import os

def _app_home():
    r"""exe/소스 어느 쪽에서 실행해도 models\bin\logs를 찾아낸다."""
    import sys
    if getattr(sys, "frozen", False):
        base = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for cand in (base, os.path.dirname(base), os.path.dirname(os.path.dirname(base))):
        if os.path.isdir(os.path.join(cand, "models")):
            return cand
    return base


_BASE = _app_home()
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

MODEL_DIR = os.path.join(_BASE, "models", "stt", "faster-whisper-large-v3-turbo")
PORT = int(os.environ.get("STT_PORT", "8792"))
DEVICE = os.environ.get("STT_DEVICE", "cuda")
COMPUTE = os.environ.get("STT_COMPUTE", "int8_float16")
LANG = os.environ.get("STT_LANG", "ko")

_model = None
_lock = threading.Lock()


def _print_wrapped(text, prefix="    ", width=None):
    """로그에 문장 전문을 1줄로 출력한다.
    줄바꿈은 GUI(tk.Text wrap=char)가 창 폭에 맞춰 처리하므로 여기서는 자르지 않는다."""
    print(prefix + str(text), flush=True)


def load():
    global _model
    from faster_whisper import WhisperModel
    t0 = time.time()
    _model = WhisperModel(MODEL_DIR, device=DEVICE, compute_type=COMPUTE)
    print("[stt] loaded in %.1fs (%s/%s)" % (time.time() - t0, DEVICE, COMPUTE), flush=True)


def pcm16_to_float(pcm: bytes) -> np.ndarray:
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    return a


def transcribe(audio: np.ndarray, language: str = None, hint: str = None):
    """language=None/'auto' → whisper 자동 감지.
    hint: 자동 감지 신뢰도가 낮을 때 재시도할 언어(번역 드롭다운)."""
    lang = (language or "").strip().lower()
    if lang in ("", "auto"):
        lang = None                      # 자동 감지
    hint = (hint or "").strip().lower() or None

    def run(code_lang):
        with _lock:
            segs, info = _model.transcribe(
                audio, language=code_lang, beam_size=5, vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 300},
                condition_on_previous_text=False,
            )
            txt = "".join(s.text for s in segs).strip()
        return txt, (getattr(info, "language", None) or code_lang), \
            float(getattr(info, "language_probability", 1.0) or 0.0)

    text, detected, proba = run(lang)
    # 자동 감지가 흔들리면(짧은 발화·잡음) 힌트 언어로 한 번 더
    if lang is None and hint and detected != hint and (not text or proba < 0.55):
        text2, detected2, proba2 = run(hint)
        if text2:
            return text2, detected2, proba2
    return text, detected, proba


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        return

    def _send(self, code, payload, ctype="application/json"):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if isinstance(payload, dict) else payload
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_GET(self):
        if self.path.startswith("/health"):
            return self._send(200, {"ok": True, "model": os.path.basename(MODEL_DIR),
                                    "device": DEVICE, "language": LANG})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        ctype = (self.headers.get("Content-Type") or "").lower()
        t0 = time.time()
        hint = None
        try:
            if "multipart/form-data" in ctype:
                env = {"REQUEST_METHOD": "POST", "CONTENT_TYPE": ctype,
                       "CONTENT_LENGTH": str(n)}
                form = cgi.FieldStorage(fp=io.BytesIO(raw), headers=self.headers, environ=env)
                item = form["file"] if "file" in form else form["audio"]
                data = item.file.read()
                lang = form.getvalue("language", LANG)
                hint = form.getvalue("hint")
                # strip WAV header
                if data[:4] == b"RIFF":
                    audio = None
                    with wave.open(io.BytesIO(data)) as w:
                        ch, sw, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
                        frames = w.readframes(w.getnframes())
                    a = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
                    if ch > 1:
                        a = a.reshape(-1, ch).mean(axis=1)
                    if sr != 16000:
                        idx = np.linspace(0, len(a) - 1, int(len(a) * 16000 / sr))
                        a = np.interp(idx, np.arange(len(a)), a).astype(np.float32)
                    audio = a
                else:
                    audio = pcm16_to_float(data)
            else:
                lang = self.headers.get("X-Language") or LANG
                hint = None
                if "language=" in self.path:
                    lang = self.path.split("language=", 1)[1].split("&")[0] or lang
                if "hint=" in self.path:
                    hint = self.path.split("hint=", 1)[1].split("&")[0] or None
                if str(lang).lower() in ("auto", ""):
                    lang = None
                if raw[:4] == b"RIFF":
                    with wave.open(io.BytesIO(raw)) as w:
                        ch, sw, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
                        frames = w.readframes(w.getnframes())
                    _a = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
                    if ch > 1:
                        _a = _a.reshape(-1, ch).mean(axis=1)
                    if sr != 16000:
                        _i = np.linspace(0, len(_a) - 1, int(len(_a) * 16000 / sr))
                        _a = np.interp(_i, np.arange(len(_a)), _a).astype(np.float32)
                    audio = _a
                else:
                    audio = pcm16_to_float(raw)
            if audio is None or audio.size == 0:
                return self._send(400, {"error": "no audio"})
            text, detected, proba = transcribe(audio, lang, hint)
        except Exception as e:
            print("[stt] ERROR %s: %s" % (type(e).__name__, e), flush=True)
            return self._send(500, {"error": str(e)[:200]})
        el = time.time() - t0
        dur = audio.size / 16000.0
        print("[stt] %.2fs audio -> %d chars in %.2fs (RTF %.2f) lang=%s p=%.2f" %
              (dur, len(text), el, el / max(dur, 0.01), detected, proba), flush=True)
        _print_wrapped(text)
        return self._send(200, {"text": text, "language": detected, "probability": round(proba, 3)})


def main():
    print("[stt] loading %s ..." % os.path.basename(MODEL_DIR), flush=True)
    load()
    print("[stt] listening 0.0.0.0:%d" % PORT, flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
