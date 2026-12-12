# local-voice-server (한글 요약)

로컬 GPU 박스에서 도는 **TTS/STT HTTP 서버**다. 콘솔 창 없는 트레이 앱으로 패키징되고 두 개의 작은
HTTP 서비스를 띄운다.

| 서비스 | 포트 | 엔진 | 모델 |
|---|---|---|---|
| TTS | 8791 | faster_qwen3_tts (CUDA, torch.compile dynamic) | Qwen3-TTS-12Hz-0.6B-CustomVoice, 화자 `sohee` |
| STT | 8792 | faster-whisper (cuda / int8_float16) | faster-whisper-large-v3-turbo |

- 엔드포인트: `/health`, `/v1/audio/speech`, `/v1/audio/speech_stream`, `/v1/audio/speech_stream_mp3`,
  `/transcribe`(PCM16 16k), `/v1/audio/transcriptions`(WAV 멀티파트)
- 런타임 폴더에 `models/`, `bin/ffmpeg.exe`, `voice_server.json`(`{"gpu":1}`)이 있으면 그대로 이식 가능
- 빌드: `build_exe.bat`(PyInstaller onedir) · 의존성 `src/requirements_locked.txt`
- 함정: sm_75에서 TTS `fp16`은 assert → bf16/fp32 유지, 트레이 종료 시 자식 프로세스·트레이 잔재 0

모델 링크는 [docs/MODELS.md](docs/MODELS.md), 에이전트용 안내는 [docs/AGENT.md](docs/AGENT.md).
