@echo off
rem Tu chay Apify lay du lieu moi va tao prompt tuan. Ket qua ghi vao du_lieu\prompt_tuan_log.txt
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo ===== %date% %time% ===== >> du_lieu\prompt_tuan_log.txt
".venv\Scripts\python.exe" prompt_tuan.py --apify >> du_lieu\prompt_tuan_log.txt 2>&1
