@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Instalowanie bibliotek (tylko za pierwszym razem trwa dluzej)...
python -m pip install -q -r requirements.txt
python run_all.py %*
pause
