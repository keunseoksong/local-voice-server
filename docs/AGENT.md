# AGENT.md — orientation for an AI agent

## What this repo is
A two-service HTTP wrapper around two local models, supervised by a tray app. There is no
web UI: clients call `:8791` (TTS) and `:8792` (STT).

## File map
```
src/voice_server.py     supervisor + tray (starts children, watchdog restart, log window, exit cleanup)
src/tts_http_server.py  ThreadingHTTPServer, model load, /v1/audio/speech[_stream][_mp3]
src/stt_http_server.py  ThreadingHTTPServer, WhisperModel, /transcribe + /v1/audio/transcriptions
src/build_exe.bat       PyInstaller onedir build (needs the build venv)
src/requirements_locked.txt  tested dependency set
config/voice_server.json     {"gpu": N} — CUDA device for both children
assets/tray_icon.ico
docs/ko/*.md            original Korean build/usage notes
```

## Runtime contract (what other repos rely on)
- TTS request: `{"text": "...", "speaker": "sohee", "language": "ko"}` -> WAV/MP3 body.
- TTS stream: same body, returns raw PCM chunks; clients concatenate.
- STT: raw `PCM16LE, 16 kHz, mono` body; response JSON `{"text": "...", "language": "ko"}`.
- Both expose `/health` returning `{"ok": true, "model": "<basename>"}` — use it for readiness.

## How to verify changes safely
1. Start the server yourself (tray), then only *call* it:
   `curl -s :8791/health` — expect `ok:true` and the model name.
2. TTS smoke test: POST a short Korean sentence to `/v1/audio/speech` and check the WAV header
   (`RIFF`, sample rate 24000 or 48000 depending on path/format).
3. STT smoke test: POST 2 s of silence as PCM16 to `/transcribe` — expect `{"text": ""}`.
4. Never kill a running GPU box process that also hosts other models; ask the operator first.

## Pitfalls
- `torch.compile` warm-up makes the first TTS call slow (seconds). Health can be OK before compile finishes.
- `fp16` on `sm_75` raises an assert — dtype is chosen at load; do not force fp16.
- Ports are fixed by design; changing them means touching every client repo.
- `_BASE` resolution supports exe (`sys.executable`) and source (`__file__`) layouts — keep both.
