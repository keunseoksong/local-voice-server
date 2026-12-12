# VoiceServer — 사용법 (TTS + STT 로컬 음성 서버)

NVIDIA GPU가 있는 Windows PC에서 **한국어 음성 합성(sohee)** 과 **음성 인식(faster-whisper large-v3-turbo)** 을
HTTP로 제공하는 **단일 실행파일** 서버입니다. 폴더째 복사하면 그대로 동작합니다(Python 설치 불필요).

---

## 1. 폴더 구조

```
D:\TTS_STT_Server\
├─ VoiceServer.exe       ← 실행파일 (이것만 실행)
├─ _internal\            ← 실행에 필요한 라이브러리 (지우면 안 됨)
├─ models\               ← TTS·STT 모델 (3.9GB, 지우면 안 됨)
│   ├─ tts\Qwen3-TTS-12Hz-0.6B-CustomVoice
│   └─ stt\faster-whisper-large-v3-turbo
├─ bin\ffmpeg.exe        ← MP3 변환용
├─ logs\                 ← tts_live.log / stt_live.log / server.log
├─ source\               ← 소스·문서·빌드 스크립트 (실행과 무관)
└─ tray_icon.ico
```

## 2. 실행 / 종료

- **실행**: `VoiceServer.exe` 더블클릭 (콘솔 창은 뜨지 않음)
- **트레이 아이콘**(작업표시줄 우측) 우클릭:
  - `TTS listening 8791 / STT listening 8792` — 현재 상태
  - **로그 창 열기 (TTS|STT)** — 좌우 분할 실시간 로그
  - 로그 폴더 열기 / TTS health 열기 / **종료**
- 시작까지 약 **30~90초** (모델 로드). 로그 창에서 `listening 0.0.0.0:8791` 이 보이면 준비 완료.

## 3. 포트

| 포트 | 용도 |
|---|---|
| **8791** | TTS (음성 합성) |
| **8792** | STT (음성 인식) |

## 4. 방화벽 허용 (다른 PC에서 접속하려면 필요)

관리자 권한 PowerShell에서 한 번만:

```powershell
New-NetFirewallRule -DisplayName "VoiceServer 8791-8792" -Direction Inbound -Action Allow `
  -Protocol TCP -LocalPort 8791,8792
New-NetFirewallRule -DisplayName "VoiceServer app" -Direction Inbound -Action Allow `
  -Program "D:\TTS_STT_Server\VoiceServer.exe"
```

(Tailscale 등 VPN을 쓴다면 **VoiceServer.exe 를 프로그램 예외**에 추가하세요 — 포트 예외로는 부족한 VPN 프로그램이 있습니다.)

## 5. 다른 PC에서 접속 확인

브라우저 또는 curl:

```
http://<이 PC의 IP>:8791/health   → {"ok": true, "sample_rate": 24000, "speaker": "sohee"}
http://<이 PC의 IP>:8792/health   → {"ok": true, "model": "faster-whisper-large-v3-turbo", ...}
```

## 6. API 사용 예

### TTS (음성 합성)

```bash
# PCM 24kHz 16bit mono (스트리밍)
curl -X POST http://<IP>:8791/v1/audio/speech_stream \
  -H "Content-Type: application/json" \
  -d '{"input":"안녕하세요. 테스트입니다.","voice":"sohee","language":"korean"}' --output out.pcm

# MP3 48kbps (대역 절약용)
curl -X POST http://<IP>:8791/v1/audio/speech_stream_mp3 \
  -H "Content-Type: application/json" \
  -d '{"input":"안녕하세요.","voice":"sohee","language":"korean"}' --output out.mp3
```

### STT (음성 인식)

```bash
# WAV 파일 (multipart)
curl -X POST "http://<IP>:8792/v1/audio/transcriptions?language=ko" \
  -F "file=@sample.wav"
# → {"text": "안녕하세요. 테스트입니다.", "language": "ko"}

# raw PCM16 16kHz mono
curl -X POST http://<IP>:8792/transcribe \
  -H "Content-Type: application/octet-stream" -H "X-Language: ko" \
  --data-binary @audio.pcm
```

## 7. GPU 선택 (트레이 메뉴)

트레이 아이콘 우클릭 → **GPU 선택** → 원하는 GPU 클릭.

- 목록은 `nvidia-smi`에서 자동으로 읽어 **이름·VRAM**까지 보여줍니다
- 현재 사용 중인 GPU에 **체크(●)** 표시
- 선택하면 `voice_server.json`에 저장되고 **자동으로 재시작**(모델 재로딩, 30~90초)

설정 파일(`D:\TTS_STT_Serveroice_server.json`)을 직접 고쳐도 됩니다:

```json
{ "gpu": 1 }
```

> 일회성으로 바꾸려면 명령줄: `VoiceServer.exe --gpu 0` (설정 파일은 그대로)

VRAM 사용량은 약 **4.3GB**(TTS 3.3 + STT 1.0)입니다.

## 8. 자동 시작

`시작프로그램` 폴더에 `VoiceServer.exe` 바로가기가 있으면 로그인 시 자동 실행됩니다.
(경로: `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`)

## 9. 문제 해결

| 증상 | 확인 |
|---|---|
| 트레이 아이콘 없음 | 프로세스 확인: `Get-Process VoiceServer`. 없으면 로그 폴더 `server.log` 확인 |
| 포트가 안 열림 | 방화벽 규칙(4번), 다른 프로세스가 8791/8792 점유 중인지 확인 |
| CUDA out of memory | GPU 여유 VRAM 4.5GB 이상 필요. 다른 GPU 작업 종료 후 재시작 |
| 소리 품질이 이상 | `logs\tts_live.log` 의 RTF(0.8 전후면 정상) 확인 |
| 응답이 느림 | 첫 요청은 모델 워밍업으로 2~3초 더 걸림 |
| 로그가 안 쌓임 | 로그 창을 열어둔 채 요청 → `logs\tts_live.log` 크기 확인 |

## 10. 문서

- `REBUILD-빌드.md` — 소스에서 다시 exe 만들기
- `requirements_locked.txt` — 빌드에 쓴 정확한 패키지 버전
