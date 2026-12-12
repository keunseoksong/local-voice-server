# local-voice-server

Local **TTS + STT** HTTP server for a Korean voice-assistant stack. Runs on a Windows GPU box
(RTX 2080 Ti class), ships as a tray application with **no console windows**, and exposes two
small OpenAI-style HTTP services.

| Service | Port | Engine | Model |
|---|---|---|---|
| TTS | `8791` | `faster_qwen3_tts` (CUDA, `torch.compile(dynamic=True)`) | `Qwen3-TTS-12Hz-0.6B-CustomVoice`, speaker **sohee** |
| STT | `8792` | `faster-whisper` (`cuda` / `int8_float16`) | `faster-whisper-large-v3-turbo` |

## Endpoints

```
GET  :8791/health
POST :8791/v1/audio/speech              -> WAV, whole utterance
POST :8791/v1/audio/speech_stream       -> raw PCM chunks while generating
POST :8791/v1/audio/speech_stream_mp3   -> MP3 48k (bundled ffmpeg)

GET  :8792/health
POST :8792/transcribe                   -> body: raw PCM16 16 kHz mono
POST :8792/v1/audio/transcriptions      -> multipart WAV (OpenAI-compatible shape)
```

Both services accept `language=` / `hint=` query hints; STT auto-detects when `language=auto`.

## Layout expected at runtime

```
<install>/
  VoiceServer.exe          # tray supervisor (starts/stops/restarts both services)
  _internal/               # PyInstaller runtime (built, not committed)
  models/tts/Qwen3-TTS-12Hz-0.6B-CustomVoice/
  models/stt/faster-whisper-large-v3-turbo/
  bin/ffmpeg.exe
  voice_server.json        # {"gpu": 1} — CUDA device selection
  logs/
```

`src/voice_server.py` finds `models/ bin/ logs/` relative to the executable, so the folder is portable.

## Build

```bat
:: dedicated build venv (see docs/ko/빌드.md)
build_exe.bat            :: PyInstaller onedir -> _internal + VoiceServer.exe
restore_venv.bat         :: recreate the build venv
```

`src/requirements_locked.txt` is the tested dependency set (torch cu12x, faster_qwen3_tts,
faster-whisper/ctranslate2, audioop-lts, ...).

## Notes / pitfalls
- `fp16` TTS on `sm_75` raises an assert — the server selects the dtype at load time; keep `bf16`/`fp32`.
- The tray supervisor keeps logs for both children in one window, split left (TTS) / right (STT).
- Exiting the tray must leave **no** service and no tray residue behind.

## Related repositories
- [`local-voice-assistant`](https://github.com/keunseoksong/local-voice-assistant) — client stack that calls these ports
- [`stackchan-korean-robot`](https://github.com/keunseoksong/stackchan-korean-robot) — robot server using the same TTS
- [`vector-korean-wirepod`](https://github.com/keunseoksong/vector-korean-wirepod) — desktop robot client

Models and download links: [`docs/MODELS.md`](docs/MODELS.md) · Agent guide: [`docs/AGENT.md`](docs/AGENT.md)
