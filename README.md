> 🤖 **AI 작성 문서 / AI-generated documentation**
> 이 문서는 **AI 에이전트**가 코드·로그·실측값을 근거로 작성했습니다. 내용이 실제 동작과 다르면 코드를 우선하세요.
> This README was written by an **AI agent** from the actual code and measured logs. When in doubt, trust the code.

---

# local-voice-server

---

# 🇰🇷 한국어

## 개요
로컬 GPU 박스(2080 Ti급)에서 도는 **TTS/STT HTTP 서버**다. 콘솔 창 없는 트레이 앱으로 패키징되고,
로봇·음성비서·폰 앱이 공통으로 호출하는 두 개의 작은 HTTP 서비스를 띄운다.

## 서비스

| 서비스 | 포트 | 엔진 | 모델 |
|---|---|---|---|
| TTS | `8791` | `faster_qwen3_tts` (CUDA, `torch.compile(dynamic=True)`) | `Qwen3-TTS-12Hz-0.6B-CustomVoice`, 화자 **sohee** |
| STT | `8792` | `faster-whisper` (`cuda` / `int8_float16`) | `faster-whisper-large-v3-turbo` |

## 엔드포인트

```
GET  :8791/health
POST :8791/v1/audio/speech              WAV, 문장 전체
POST :8791/v1/audio/speech_stream       생성되는 동안 raw PCM 조각
POST :8791/v1/audio/speech_stream_mp3   MP3 48k (동봉 ffmpeg)

GET  :8792/health
POST :8792/transcribe                   body = PCM16 16kHz mono 원본
POST :8792/v1/audio/transcriptions      multipart WAV (OpenAI 호환 형태)
```

`language=` / `hint=` 쿼리 힌트를 받는다. STT는 `language=auto`면 자동 감지.

## 런타임 폴더 구조

```
<설치 폴더>/
  VoiceServer.exe          # 트레이 감독 프로세스(두 서비스 시작·종료·재시작)
  _internal/               # PyInstaller 런타임(빌드 산출물, 저장소 미포함)
  models/tts/Qwen3-TTS-12Hz-0.6B-CustomVoice/
  models/stt/faster-whisper-large-v3-turbo/
  bin/ffmpeg.exe
  voice_server.json        # {"gpu": 1} — CUDA 장치 선택
  logs/
```

`src/voice_server.py`는 실행 파일 기준으로 `models/ bin/ logs/`를 찾으므로 **폴더째 복사해도 그대로 동작**한다.

## 빌드
```bat
build_exe.bat      :: PyInstaller onedir -> _internal + VoiceServer.exe
restore_venv.bat   :: 빌드 venv 재생성
```
`src/requirements_locked.txt`가 검증된 의존성 세트다(torch cu12x, faster_qwen3_tts, ctranslate2 등).

## 주의 / 함정
- `sm_75`에서 TTS `fp16`은 assert가 난다 — 서버가 로드 시 dtype을 고르므로 fp16을 강제하지 말 것.
- `torch.compile` 워밍업 때문에 **첫 TTS 호출이 느리다**. `/health`가 먼저 OK가 될 수 있다.
- 트레이 감독 창은 TTS(왼쪽)·STT(오른쪽) 로그를 한 창에 나눠 보여준다.
- 트레이를 종료하면 **자식 프로세스·트레이 잔재가 0**이어야 정상이다.
- 포트는 고정 설계다. 바꾸면 이 서버를 쓰는 모든 repo를 같이 고쳐야 한다.

---

# 🇬🇧 English

Local **TTS + STT** HTTP server for a Korean voice-assistant stack. Runs on a Windows GPU box
(RTX 2080 Ti class), ships as a tray application with **no console windows**, and exposes two
small OpenAI-style HTTP services.

| Service | Port | Engine | Model |
|---|---|---|---|
| TTS | `8791` | `faster_qwen3_tts` (CUDA, `torch.compile(dynamic=True)`) | `Qwen3-TTS-12Hz-0.6B-CustomVoice`, speaker **sohee** |
| STT | `8792` | `faster-whisper` (`cuda` / `int8_float16`) | `faster-whisper-large-v3-turbo` |

### Endpoints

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

### Layout expected at runtime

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

### Build

```bat
:: dedicated build venv (see docs/ko/빌드.md)
build_exe.bat            :: PyInstaller onedir -> _internal + VoiceServer.exe
restore_venv.bat         :: recreate the build venv
```

`src/requirements_locked.txt` is the tested dependency set (torch cu12x, faster_qwen3_tts,
faster-whisper/ctranslate2, audioop-lts, ...).

### Notes / pitfalls
- `fp16` TTS on `sm_75` raises an assert — the server selects the dtype at load time; keep `bf16`/`fp32`.
- The tray supervisor keeps logs for both children in one window, split left (TTS) / right (STT).
- Exiting the tray must leave **no** service and no tray residue behind.

### Related repositories
- [`local-voice-assistant`](https://github.com/keunseoksong/local-voice-assistant) — client stack that calls these ports
- [`stackchan-korean-robot`](https://github.com/keunseoksong/stackchan-korean-robot) — robot server using the same TTS
- [`vector-korean-wirepod`](https://github.com/keunseoksong/vector-korean-wirepod) — desktop robot client

Models and download links: [`docs/MODELS.md`](docs/MODELS.md) · Agent guide: [`docs/AGENT.md`](docs/AGENT.md)

---

# License / 라이선스

- **Our code**: MIT — see [`LICENSE`](LICENSE).
- **Third-party components** (bundled source, runtime deps, fonts, models): see
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Each part keeps its own license; nothing here is
  GPL/AGPL, so MIT + Apache-2.0 + OFL components combine without copyleft conflict.
- **Models are not distributed** — download links only (`docs/MODELS.md`). Model licenses (Apache-2.0 for
  Qwen3-TTS, MIT for Whisper weights) apply to whoever downloads them.

자체 코드는 MIT, 서드파티는 각자의 라이선스를 따릅니다(고지는 `THIRD_PARTY_NOTICES.md`).
모델 가중치는 저장소에 포함하지 않고 링크만 제공합니다 — 가중치 라이선스는 내려받는 사람에게 적용됩니다.
