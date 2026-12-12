@echo off
cd /d D:\TTS_STT_Server
if not exist logs mkdir logs
if not exist build mkdir build
if not exist build\work mkdir build\work
echo ==== [build] start %DATE% %TIME% (onedir windowed) ==== > logs\build.log
"H:\AI_Models\MichelVoice_BackUP\BUILD TOOL\python\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --windowed ^
 --name VoiceServer ^
 --icon D:\TTS_STT_Server\tray_icon.ico ^
 --distpath D:\TTS_STT_Server\build\dist ^
 --workpath D:\TTS_STT_Server\build\work ^
 --specpath D:\TTS_STT_Server\build ^
 --paths D:\TTS_STT_Server\source ^
 --collect-all faster_qwen3_tts ^
 --collect-all faster_whisper ^
 --collect-submodules ctranslate2 ^
 --hidden-import transformers ^
 --hidden-import tokenizers ^
 --hidden-import safetensors ^
 --hidden-import huggingface_hub ^
 D:\TTS_STT_Server\source\voice_server.py >> logs\build.log 2>&1
if errorlevel 1 (echo ==== [build] FAIL rc=%ERRORLEVEL% ==== >> logs\build.log & exit /b 1)
echo ---- [deploy] copy to root ---- >> logs\build.log
robocopy "D:\TTS_STT_Server\build\dist\VoiceServer\_internal" "D:\TTS_STT_Server\_internal" /E /NFL /NDL /NJH /NJS /NP >> logs\build.log 2>&1
copy /Y "D:\TTS_STT_Server\build\dist\VoiceServer\VoiceServer.exe" "D:\TTS_STT_Server\VoiceServer.exe" >> logs\build.log 2>&1
echo ==== [build] rc=%ERRORLEVEL% ==== >> logs\build.log
