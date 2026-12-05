@echo off
rem 프리미엄 비밀번호 변경 도우미 (더블클릭으로 실행)
chcp 65001 >nul
cd /d "%~dp0"
python change_premium_pass.py
echo.
echo (창을 닫으려면 아무 키나 누르세요)
pause >nul
