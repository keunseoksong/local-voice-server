# Models

No weights are stored in this repository — download them into `models/` next to the executable.

| Role | Model | Source | Notes |
|---|---|---|---|
| TTS | `Qwen3-TTS-12Hz-0.6B-CustomVoice` | https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice | ~1.2 GB; speaker name `sohee`; needs `faster_qwen3_tts` loader |
| STT | `faster-whisper-large-v3-turbo` | https://huggingface.co/Systran/faster-whisper-large-v3-turbo | CTranslate2 int8 build; ~1.6 GB |
| VAD (stackchan repo) | Silero VAD | https://github.com/snakers4/silero-vad | `models/snakers4_silero-vad` |
| ffmpeg | static build | https://www.gyan.dev/ffmpeg/builds/ | put `ffmpeg.exe` in `bin/` |

Download (example, behind a mirror if HF is blocked):

```bash
hf download Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice --local-dir models/tts/Qwen3-TTS-12Hz-0.6B-CustomVoice
hf download Systran/faster-whisper-large-v3-turbo --local-dir models/stt/faster-whisper-large-v3-turbo
```
