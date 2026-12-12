# VoiceServer — 재빌드 절차 (소스 → exe)

2026-12-04 기준 실제 빌드 환경입니다. **Windows 10/11 + NVIDIA GPU(CUDA 12.8 드라이버)** 전제.

## 0. 준비물

| 항목 | 값 |
|---|---|
| Python | **3.12.14 (64-bit)** — 3.13은 `cgi` 모듈 제거로 STT 서버가 깨짐 |
| PyInstaller | 6.22.3 |
| pip 미러(중국) | `-i https://pypi.tuna.tsinghua.edu.cn/simple` |

## 1. 가상환경 만들기

```bat
cd /d D:\TTS_STT_Server
py -3.12 -m venv python
python\Scripts\python.exe -m pip install -U pip
```

## 2. 패키지 설치

torch는 **cu128 휠**(알리윤 미러)을 씁니다. 일반 PyPI의 torch는 CUDA DLL이 맞지 않을 수 있습니다.

```bat
python\Scripts\python.exe -m pip install ^
  "torch @ https://mirrors.aliyun.com/pytorch-wheels/cu128/torch-2.11.0%2Bcu128-cp312-cp312-win_amd64.whl" ^
  "torchaudio @ https://mirrors.aliyun.com/pytorch-wheels/cu128/torchaudio-2.11.0%2Bcu128-cp312-cp312-win_amd64.whl" ^
  -i https://pypi.tuna.tsinghua.edu.cn/simple

python\Scripts\python.exe -m pip install ^
  transformers==5.18.0 tokenizers==0.23.3 safetensors==0.8.0 huggingface_hub==1.33.0 ^
  faster-whisper==1.2.1 ctranslate2==4.8.5 faster-qwen3-tts==0.5.4 ^
  numpy==2.5.4 pillow==12.3.0 pystray==0.19.5 pyinstaller==6.22.3 ^
  -i https://pypi.tuna.tsinghua.edu.cn/simple
```

> 정확한 전체 목록: `requirements_locked.txt` (126개)

## 3. 빌드

`build_exe.bat` 을 그대로 실행합니다(= 아래 명령과 동일).

```bat
python\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed ^
 --name VoiceServer ^
 --distpath D:\TTS_STT_Server\build\dist ^
 --workpath D:\TTS_STT_Server\build\work ^
 --specpath D:\TTS_STT_Server\build ^
 --paths D:\TTS_STT_Server\source ^
 --collect-all faster_qwen3_tts ^
 --collect-all faster_whisper ^
 --collect-submodules ctranslate2 ^
 --hidden-import transformers --hidden-import tokenizers ^
 --hidden-import safetensors --hidden-import huggingface_hub ^
 D:\TTS_STT_Server\source\voice_server.py
```

빌드 결과 배치(= 스크립트가 자동 수행):

```bat
robocopy build\dist\VoiceServer\_internal _internal /E
copy /Y build\dist\VoiceServer\VoiceServer.exe VoiceServer.exe
```

- 소요: 약 **5~8분** (압축 없음, onedir)
- 산출물: `VoiceServer.exe` **79.6MB** + `_internal\` **4.6GB**

## 4. 구조 (왜 이렇게 만들었나)

| 파일 | 역할 |
|---|---|
| `source\voice_server.py` | 진입점 — TTS·STT를 **한 프로세스**(스레드 2개)로 실행, 트레이, 로그 창(좌 TTS/우 STT) |
| `source\tts_http_server.py` | TTS HTTP 서버(8791). PCM / MP3(ffmpeg) 스트리밍 |
| `source\stt_http_server.py` | STT HTTP 서버(8792). WAV·raw PCM 지원, 길이 제한 없음 |
| `source\build_exe.bat` | 위 빌드 명령 |
| `source\backup\` | 개편 전 원본·백업 |

핵심 설계 포인트:

1. **한 프로세스** — onefile/onedir 모두 자식 프로세스를 띄우면 재기동 비용·VPN 예외가 늘어남
2. **모델은 exe 밖(`models\`)** — exe 무게·업데이트 분리
3. **windowed 빌드 + 안전 sink** — PyInstaller windowed 앱은 `sys.stdout=None` 이라 라이브러리 `print` 한 줄에 죽는다. `_install_streams()` 가 `logs\server.log` 로 우회
4. **ffmpeg `CREATE_NO_WINDOW`** — 자식 콘솔 창 깜빡임 방지
5. **로그는 모듈별 파일 직결** — 스레드 이름으로 라우팅하면 HTTP 핸들러(`Thread-N`)가 한쪽으로 몰린다

## 5. 주의

- 로그 문자열은 **영문**으로 둔다. cp949 소스를 UTF-8로 옮기면 한글이 리터럴로 굳어(모자이크) 로그가 깨진다.
- `models\` 와 `bin\ffmpeg.exe` 는 빌드 산출물에 포함되지 않는다 — 별도로 같이 배포해야 한다.
- Python 3.13 이상에서는 `stt_http_server.py` 의 `cgi` import를 `email.parser`로 바꿔야 한다.
