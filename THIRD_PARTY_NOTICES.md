# Third-party notices / 서드파티 고지

This repository is released under the MIT license (see `LICENSE`) for the code we wrote.
It also contains or depends on the third-party components listed below. Their licenses apply to
their own parts, and the notices here are kept so redistributors can comply with them.

이 저장소의 **자체 작성 코드**는 MIT(아래 `LICENSE`)다. 함께 들어 있거나 의존하는 서드파티 구성요소는
아래 목록의 라이선스를 따르며, 재배포 시 고지 의무를 지킬 수 있도록 이 파일을 함께 둔다.

| Component | License | How it is used here |
|---|---|---|
| Qwen3-TTS (model) | Apache-2.0 | **not included** — download link only (`docs/MODELS.md`) |
| faster-whisper (models) | MIT | **not included** — download link only |
| `faster-whisper` / CTranslate2 (libs) | MIT | runtime dependency in the build venv |
| PyTorch | BSD-3-Clause | runtime dependency |
| ffmpeg | LGPL/GPL (build-dependent) | **not included** — `bin/ffmpeg.exe` is supplied by the user |
| NumPy, soundfile, aiohttp | BSD-3 / Apache-2.0 | runtime dependencies |

Notes
- Apache-2.0 (Qwen3-TTS) requires that you keep the license and NOTICE of the model when you redistribute
  the weights. This repository never ships weights, so the obligation belongs to whoever downloads them.
- ffmpeg licences differ per build: the common "essentials" static builds are GPL, some shared builds are
  LGPL. If you repackage this folder, check the build you ship.
