@echo off
chcp 65001 >nul
echo ====================================================
echo   Dong goi DocCraft thanh 1 file DocCraft.exe
echo ====================================================

python --version >nul 2>&1
if errorlevel 1 (
    echo [LOI] Khong tim thay Python. Vui long cai Python 3.10+ tu https://python.org
    pause
    exit /b 1
)

echo [1/3] Tao moi truong ao va cai thu vien...
python -m venv .venv_win
call .venv_win\Scripts\activate.bat
pip install --upgrade pip
pip install -r requirements.txt

echo [2/3] Kiem tra Tesseract OCR (tuy chon nhung vao .exe)...
set TESS_ARG=
if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
    echo Tim thay Tesseract-OCR tai C:\Program Files\Tesseract-OCR - se nhung kem vao .exe!
    set TESS_ARG=--add-data "C:\Program Files\Tesseract-OCR;tesseract"
) else (
    echo [Luu y] Chua cai Tesseract-OCR. Van build duoc .exe (sua PDF OK), cai them Tesseract-OCR (kem goi vie) de quet OCR anh scan.
)

echo [3/3] Dang tao file dist\DocCraft.exe...
pyinstaller --noconfirm --onefile --name "DocCraft" ^
    --add-data "frontend;frontend" ^
    %TESS_ARG% ^
    --hidden-import "backend.app" ^
    --hidden-import "uvicorn.logging" ^
    --hidden-import "uvicorn.loops" ^
    --hidden-import "uvicorn.loops.auto" ^
    --hidden-import "uvicorn.protocols" ^
    --hidden-import "uvicorn.protocols.http" ^
    --hidden-import "uvicorn.protocols.http.auto" ^
    --hidden-import "uvicorn.protocols.websockets" ^
    --hidden-import "uvicorn.protocols.websockets.auto" ^
    --hidden-import "uvicorn.lifespan" ^
    --hidden-import "uvicorn.lifespan.on" ^
    --hidden-import "multipart" ^
    launcher.py

echo.
echo ====================================================
echo   HOAN TAT! File cua ban o tai: dist\DocCraft.exe
echo ====================================================
pause
