@echo off
echo ==== restore start %DATE% %TIME% ==== > D:\TTS_STT_Server\logs\restore.log
robocopy "H:\AI_Models\TTS_STT_Server\python" "D:\TTS_STT_Server\python" /E /NFL /NDL /NJH /NJS /NP >> D:\TTS_STT_Server\logs\restore.log 2>&1
robocopy "H:\AI_Models\TTS_STT_Server\base_python" "D:\TTS_STT_Server\base_python" /E /NFL /NDL /NJH /NJS /NP >> D:\TTS_STT_Server\logs\restore.log 2>&1
echo ==== restore DONE %DATE% %TIME% ==== >> D:\TTS_STT_Server\logs\restore.log
