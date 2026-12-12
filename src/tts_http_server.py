# -*- coding: utf-8 -*-
"""Local TTS HTTP server (OpenAI compatible).

- /v1/audio/speech        : synthesize whole text, return once
- /v1/audio/speech_stream : stream chunks as they are generated
- /v1/audio/speech_stream_mp3 : stream as MP3 48k (ffmpeg)
"""
import json
import re
import os
import subprocess
import textwrap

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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import torch

MODEL_PATH = os.path.join(_BASE, "models", "tts", "Qwen3-TTS-12Hz-0.6B-CustomVoice")
PORT = int(os.environ.get("TTS_PORT", "8791"))
DEFAULT_SPEAKER = os.environ.get("TTS_SPEAKER", "sohee")
DEFAULT_LANG = os.environ.get("TTS_LANG", "korean")
MAX_CHARS = 800
CHUNK_SIZE = int(os.environ.get("TTS_CHUNK_SIZE", "4"))
# 스트리밍 페이싱: 보낸 오디오가 재생보다 이만큼(초) 앞서면 쉰다.
PACE_LEAD = float(os.environ.get("TTS_PACE_LEAD", "0.5"))
# portable: prefer the ffmpeg inside this folder, else PATH
_FF_LOCAL = os.path.join(_BASE, "bin", "ffmpeg.exe")
FFMPEG = os.environ.get("FFMPEG") or (_FF_LOCAL if os.path.exists(_FF_LOCAL) else "ffmpeg")
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0   # 콘솔 창 깜빡임 방지

_model = None
_sr = 24000
_lock = threading.Lock()


def _print_wrapped(text, prefix="    ", width=None):
    """로그에 문장 전문을 1줄로 출력한다.
    줄바꿈은 GUI(tk.Text wrap=char)가 창 폭에 맞춰 처리하므로 여기서는 자르지 않는다."""
    print(prefix + str(text), flush=True)

_fatal_hook = None

# --- 최신 우선(새 발화가 오면 옛 발화 폐기) ---
_epoch = 0
_epoch_guard = threading.Lock()
_cancel_evt = None


def _new_stream_request():
    """새 요청 = 새 발화. 이전 생성과 대기 중인 옛 요청을 모두 무효화(최신 우선)."""
    global _epoch, _cancel_evt
    with _epoch_guard:
        prev = _cancel_evt
        _epoch += 1
        _cancel_evt = threading.Event()
        mine_epoch, mine_evt = _epoch, _cancel_evt
    if prev is not None:
        prev.set()
    return mine_epoch, mine_evt


def _current_epoch():
    with _epoch_guard:
        return _epoch


def set_fatal_hook(fn):
    """voice_server 가 자기 재시작 함수를 꽂는다(죽은 컨텍스트는 복구 불가)."""
    global _fatal_hook
    _fatal_hook = fn


def _cuda_sync(timeout=None):
    """중단된 생성이 남긴 CUDA 작업을 끝까지 기다린다(다음 요청 오염 방지).

    ★ timeout 을 주면 별도 스레드로 돌리고 최대 그 초만 기다린다.
      죽은 컨텍스트(cudaErrorIllegalInstruction)에서는 synchronize() 가 **영원히**
      돌아오지 않는다 — 2026-12-12 실측: FATAL 직후 이 호출에 걸려 재시작 경로가
      얼어붙고, 자식 프로세스들은 30초를 기다린 뒤 'already running - exit' 로 죽어
      결국 재로드 전까지 복구가 안 됐다. 치명 경로에서는 반드시 timeout 을 준다.
    """
    def _do():
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.synchronize()
        except Exception:
            pass

    if not timeout:
        _do()
        return
    try:
        _t = threading.Thread(target=_do, daemon=True, name="cuda-sync")
        _t.start()
        _t.join(timeout)
    except Exception:
        pass


def _hard_exit(code=0):
    """죽은 CUDA 컨텍스트에서는 os._exit() 조차 끝나지 않는다(2026-12-12 실측).

    os._exit → ExitProcess 는 DLL detach 를 돌리는데, 깨진 nvcuda/cudart 의 DllMain 이
    거기서 멈춰 프로세스가 살아남는다 → 뮤텍스를 계속 쥐어 재시작 자식이
    'already running - exit' 로 죽는다. TerminateProcess 는 그 정리를 건너뛴다.
    """
    try:
        if os.name == "nt":
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.TerminateProcess(k32.GetCurrentProcess(), int(code))
    except Exception:
        pass
    try:
        os._exit(code)
    except Exception:
        pass


def _fatal_cuda(exc):
    """CUDA 상태가 죽었으면 True — 이 프로세스는 재시작만이 답이다."""
    name = type(exc).__name__
    msg = str(exc)
    if name == "AcceleratorError" or "CUDA" in msg or "cuda" in msg:
        print("[tts] FATAL %s: %s" % (name, msg[:400]), flush=True)
        # 원문·트레이스백을 stderr 로도 남긴다. 이 경로는 _Sink 를 타고
        # logs\server.log 에 append 되므로, 재기동해도 사라지지 않는다.
        try:
            import sys
            import traceback
            sys.stderr.write("[tts] FATAL-TRACE %s: %s\n" % (name, msg))
            sys.stderr.write(traceback.format_exc())
            sys.stderr.flush()
        except Exception:
            pass
        _cuda_sync(timeout=2.0)      # 죽은 컨텍스트에서 절대 멈추지 않게
        if _fatal_hook:
            try:
                _fatal_hook()
            except Exception:
                pass
        # 훅이 살아 돌아오면(정상 경로는 훅 안에서 하드 종료한다) 여기서 확실히 내린다.
        _hard_exit(9)
        return True
    return False


def load_model():
    global _model, _sr
    from faster_qwen3_tts import FasterQwen3TTS
    # dtype 선택:
    #  - TTS_DTYPE=fp16|bf16|auto (기본 auto)
    #  - auto: sm_80+ 는 bf16 네이티브 → bf16, sm<80(Turing 2080Ti)은 bf16 이 에뮬레이션이라
    #    torch.cuda.is_bf16_supported() 가 True 를 돌려줘도 fp16 이 훨씬 빠르다.
    _dte = os.environ.get("TTS_DTYPE", "auto").strip().lower()
    try:
        _cap = torch.cuda.get_device_capability()
    except Exception:
        _cap = (0, 0)
    if _dte in ("fp16", "float16", "half"):
        dtype = torch.float16
    elif _dte in ("bf16", "bfloat16"):
        dtype = torch.bfloat16
    else:
        # auto 는 안전한 쪽(bf16)을 고른다.
        # 2080Ti(sm_75)에서 fp16 을 시도하면 로드 직후 warmup 에서
        # "CUDA error: device-side assert triggered" 가 난다(2026-12-10 실측).
        # bf16 은 에뮬레이션이라 느리지만 정상 동작한다.
        dtype = torch.bfloat16
    print("[tts] dtype=%s cap=%s (TTS_DTYPE=%s)" % (dtype, _cap, _dte), flush=True)
    t0 = time.time()
    _model = FasterQwen3TTS.from_pretrained(MODEL_PATH, device="cuda", dtype=dtype)
    # torch.compile 실험(환경변수 TTS_COMPILE=1 일 때만). 실패하면 원본 그대로 쓴다.
    if os.environ.get("TTS_COMPILE", "0").strip() == "1":
        try:
            _model.generate_custom_voice_streaming = torch.compile(
                _model.generate_custom_voice_streaming, dynamic=True
            )
            print("[tts] torch.compile applied", flush=True)
        except Exception as _ce:
            print("[tts] torch.compile failed: %r" % (_ce,), flush=True)
    _sr = int(getattr(_model, "sample_rate", 24000) or 24000)
    print("[tts] loaded in %.1fs sr=%d chunk=%d dtype=%s" % (time.time() - t0, _sr, CHUNK_SIZE, dtype), flush=True)


def _gen(text, speaker, language, instruct=None):
    """紐⑤뜽 ?ㅽ듃由щ컢 ?쒕꼫?덉씠?? ?몄텧?먭? _lock ???↔퀬 ?덉뼱???쒕떎."""
    spk = speaker or DEFAULT_SPEAKER
    lang = language or DEFAULT_LANG
    text = (text or "").strip()
    if not text:
        raise ValueError("empty text")
    tokens = max(256, min(4096, len(text) * 8))
    return _model.generate_custom_voice_streaming(
        text=text,
        speaker=spk,
        language=lang,
        instruct=instruct,  # 감정 지시(옵션)
        chunk_size=CHUNK_SIZE,
        max_new_tokens=tokens,
        non_streaming_mode=False,
    )


def _chunk_bytes(item, sr_default):
    sr = sr_default
    if isinstance(item, tuple):
        audio, sr_i = item[0], item[1]
        sr = int(sr_i or sr)
        arr = np.asarray(audio, dtype=np.float32)
    else:
        a = getattr(item, "audio", None)
        if a is None:
            return None, sr
        arr = np.asarray(a, dtype=np.float32)
        sr = int(getattr(item, "sample_rate", None) or sr)
    arr = np.squeeze(arr)
    if arr.size == 0:
        return None, sr
    return np.clip(arr * 32768, -32768, 32767).astype(np.int16).tobytes(), sr


def _split_text(text, limit=MAX_CHARS):
    """湲?湲??臾몄옣 寃쎄퀎?먯꽌 limit ?댄븯 議곌컖?쇰줈 ?섎늿??"""
    text = (text or "").strip()
    if len(text) <= limit:
        return [text] if text else []
    parts = []
    cur = ""
    for sent in re.split(r"(?<=[.!?。？！…\n])\s*", text):
        sent = sent.strip()
        if not sent:
            continue
        while len(sent) > limit:
            cut = sent.rfind(" ", 0, limit)
            if cut < limit * 0.6:
                cut = limit
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if not sent:
            continue
        if len(cur) + len(sent) + 1 > limit:
            parts.append(cur.strip())
            cur = sent
        else:
            cur = (cur + " " + sent).strip() if cur else sent
    if cur:
        parts.append(cur.strip())
    return [x for x in parts if x]


def stream_synth(text, speaker=None, language=None, instruct=None, epoch=None, cancel=None):
    for piece in _split_text(text):
        if cancel is not None and cancel.is_set():
            print("[tts] stream dropped (superseded before piece)", flush=True)
            return
        if epoch is not None and epoch != _current_epoch():
            print("[tts] stream dropped (stale epoch %d<%d)" % (epoch, _current_epoch()), flush=True)
            return
        with _lock:
            if cancel is not None and cancel.is_set():
                print("[tts] stream dropped (superseded at lock)", flush=True)
                return
            if epoch is not None and epoch != _current_epoch():
                print("[tts] stream dropped (stale epoch at lock)", flush=True)
                return
            gen = _gen(piece, speaker, language, instruct)
            sr = _sr
            _sent_s = 0.0                 # 보낸 오디오 길이(초)
            _t_send = time.time()
            try:
                for item in gen:
                    if cancel is not None and cancel.is_set():
                        print("[tts] stream break (superseded before send)", flush=True)
                        break
                    if epoch is not None and epoch != _current_epoch():
                        print("[tts] stream break (stale epoch before send)", flush=True)
                        break
                    chunk, sr = _chunk_bytes(item, sr)
                    if chunk:
                        yield chunk
                        # 재생 속도에 맞춰 흘려보낸다(클라이언트 큐가 쌓이지 않게)
                        _sent_s += len(chunk) / 2.0 / float(sr or 24000)
                        _lead = _sent_s - (time.time() - _t_send)
                        if _lead > PACE_LEAD:
                            time.sleep(min(0.25, _lead - PACE_LEAD + 0.05))
                    if cancel is not None and cancel.is_set():
                        print("[tts] stream break (superseded mid-generation)", flush=True)
                        break
                    if epoch is not None and epoch != _current_epoch():
                        print("[tts] stream break (stale epoch mid-generation)", flush=True)
                        break
            finally:
                # barge-in 등으로 소비자가 끊기면 여기로 온다.
                # 남은 CUDA 그래프 작업이 아직 날아가는 중이므로 끝까지 기다린 뒤
                # 락을 놓아야 다음 요청이 같은 정적 버퍼를 오염시키지 않는다.
                try:
                    gen.close()
                except Exception:
                    pass
                _cuda_sync(timeout=5.0)


def synth(text, speaker=None, language=None, instruct=None, epoch=None, cancel=None):
    parts = []
    sr = _sr
    pieces = _split_text(text)
    if not pieces:
        raise ValueError("empty text")
    for _piece in pieces:
        if epoch is not None and epoch != _current_epoch():
            print("[tts] dropped (stale epoch)", flush=True)
            break
        if cancel is not None and cancel.is_set():
            print("[tts] dropped (superseded)", flush=True)
            break
        _parts_chunk, sr = _synth_one(_piece, speaker, language, instruct, epoch, cancel)
        parts.extend(_parts_chunk)
    if not parts:
        raise RuntimeError("no audio produced")
    return b"".join(parts), sr


def _synth_one(piece, speaker=None, language=None, instruct=None, epoch=None, cancel=None):
    parts = []
    sr = _sr
    with _lock:
        if epoch is not None and epoch != _current_epoch():
            print("[tts] dropped (stale epoch at lock)", flush=True)
            return parts, sr
        gen = _gen(piece, speaker, language, instruct)
        try:
            for item in gen:
                chunk, sr = _chunk_bytes(item, sr)
                if chunk:
                    parts.append(chunk)
                if cancel is not None and cancel.is_set():
                    print("[tts] break (superseded mid-generation)", flush=True)
                    break
                if epoch is not None and epoch != _current_epoch():
                    print("[tts] break (stale epoch mid-generation)", flush=True)
                    break
        finally:
            try:
                gen.close()
            except Exception:
                pass
            _cuda_sync(timeout=5.0)
    return parts, sr


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        return

    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_GET(self):
        if self.path.startswith("/health"):
            body = json.dumps({"ok": True, "sample_rate": _sr, "speaker": DEFAULT_SPEAKER}).encode()
            return self._send(200, body, "application/json")
        self._send(404, b'{"error":"not found"}', "application/json")

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            req = json.loads(raw.decode("utf-8", errors="replace") or "{}")
        except Exception:
            req = {}
        text = req.get("input") or req.get("text") or ""
        if not str(text).strip():
            return self._send(400, b'{"error":"no input"}', "application/json")
        # 문장부호·공백만 있는 입력은 합성하지 않는다.
        # (1글자짜리 파편이 8~10초 헛소리 오디오로 나오는 것을 실측)
        if not re.sub(r"[^0-9A-Za-z가-힣]", "", str(text)):
            print("[tts] skip (no meaningful chars) %r" % str(text)[:12], flush=True)
            return self._send(204, b"", "audio/pcm")

        t0 = time.time()

        _mp3 = ("mp3" in self.path) or (str(req.get("format") or "").lower() == "mp3")
        _want_stream = bool(req.get("stream")) or self.path.startswith("/v1/audio/speech_stream") or _mp3
        # 폰 경로(mp3 스트림)는 요청마다 독립이다 — 폰은 다음 문장을 미리 준비(prefetch)
        # 하므로 "가장 최근 요청이 이긴다" 규칙을 적용하면 앞 문장이 44바이트(빈 mp3)로
        # 잘려 재생에 실패한다(2026-12-11 실측: mp3 28chars -> 44 bytes, superseded).
        # 중단은 클라이언트가 fetch 를 끊으면(BrokenPipe) 그 요청만 끝난다.
        if _want_stream and _mp3:
            _epoch_id, _cancel = None, None
        else:
            # 스트림이든 아니든 '가장 최근 요청'이 이긴다.
            # (오버레이 타이핑 답변은 plain 으로 오므로 stream 만 올리면 엔진 발화를 못 끊는다)
            _epoch_id, _cancel = _new_stream_request()
        print("[tts] req kind=%s epoch=%s len=%d" %
              ("stream" if _want_stream else "plain",
               str(_epoch_id) if _epoch_id is not None else "indep", len(str(text))), flush=True)
        _print_wrapped(str(text))
        if _want_stream and _mp3:
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            total = 0
            first = None
            proc = None
            try:
                proc = subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error",
                                         "-f", "s16le", "-ar", str(_sr), "-ac", "1", "-i", "pipe:0",
                                         "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", "pipe:1"],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, bufsize=0,
                                        creationflags=_NO_WINDOW)
                _args = (str(text), req.get("voice") or req.get("speaker"),
                         req.get("language"), req.get("instruct"))
                def _feed():
                    try:
                        for _c in stream_synth(*_args, epoch=_epoch_id, cancel=_cancel):
                            proc.stdin.write(_c)
                    except Exception:
                        pass
                    finally:
                        try:
                            proc.stdin.close()
                        except Exception:
                            pass
                threading.Thread(target=_feed, daemon=True).start()
                while True:
                    _d = proc.stdout.read(4096)
                    if not _d:
                        break
                    if first is None:
                        first = time.time() - t0
                    self.wfile.write(_d)
                    self.wfile.flush()
                    total += len(_d)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as _e:
                print("[tts] mp3 ERROR %s: %s" % (type(_e).__name__, _e), flush=True)
            finally:
                if proc is not None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                _cuda_sync(timeout=5.0)
            el = time.time() - t0
            print("[tts] mp3 %dchars -> %d bytes (first %.2fs, total %.2fs)"
                  % (len(str(text)), total, first or 0.0, el), flush=True)
            return
        if _want_stream:
            self.send_response(200)
            self.send_header("Content-Type", "audio/pcm")
            self.send_header("X-Sample-Rate", str(_sr))
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            total = 0
            first = None
            chunks_n = 0
            aborted = False
            try:
                for chunk in stream_synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct"), epoch=_epoch_id, cancel=_cancel):
                    if first is None:
                        first = time.time() - t0
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    total += len(chunk)
                    chunks_n += 1
            except (BrokenPipeError, ConnectionResetError):
                aborted = True          # 클라이언트가 끊었다(barge-in)
            except Exception as e:
                aborted = True
                print("[tts] stream ERROR %s: %s" % (type(e).__name__, e), flush=True)
                _fatal_cuda(e)
            dur = total / 2.0 / float(_sr)
            el = time.time() - t0
            print("[tts] stream %d chars -> %.2fs audio (first %.2fs, total %.2fs, chunks %d, RTF %.2f)%s"
                  % (len(str(text)), dur, first or 0.0, el, chunks_n, el / max(dur, 0.01),
                     " [aborted]" if aborted else ""), flush=True)
            return

        try:
            pcm, sr = synth(str(text), req.get("voice") or req.get("speaker"), req.get("language"), req.get("instruct"), epoch=_epoch_id, cancel=_cancel)
        except Exception as e:
            print("[tts] ERROR %s: %s" % (type(e).__name__, e), flush=True)
            _fatal_cuda(e)
            return self._send(500, json.dumps({"error": str(e)[:160]}).encode(), "application/json")
        dur = len(pcm) / 2.0 / sr
        el = time.time() - t0
        print("[tts] %d chars -> %.2fs audio in %.2fs (RTF %.2f)" % (len(str(text)), dur, el, el / max(dur, 0.01)), flush=True)
        self._send(200, pcm, "audio/pcm", {"X-Sample-Rate": str(sr)})


def main():
    print("[tts] loading model...", flush=True)
    load_model()
    try:
        _t0 = time.time()
        # 실제 대화와 비슷한 길이로 데운다. torch.compile 은 입력 길이(시퀀스)가 바뀌면
        # 그래프를 다시 컴파일하므로, "Warm up." 같은 8자 문장만 데우면 실사용 첫 문장에서
        # 또 컴파일이 걸린다.
        _warm = "안녕하세요. 지금 목소리를 준비하고 있어요. 잠시만 기다려 주세요."
        for _ in stream_synth(_warm, DEFAULT_SPEAKER, DEFAULT_LANG):
            pass
        print("[tts] warmup done in %.1fs" % (time.time() - _t0), flush=True)
    except Exception as _e:
        print("[tts] warmup skipped: %s: %s" % (type(_e).__name__, _e), flush=True)
    print("[tts] listening 0.0.0.0:%d" % PORT, flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
