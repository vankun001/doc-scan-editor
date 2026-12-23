import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import pytesseract
import uvicorn


def _configure_tesseract() -> None:
    """Locate bundled or system Tesseract OCR executable on Windows."""
    candidates = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = Path(sys._MEIPASS)
        candidates.append(meipass / "tesseract" / "tesseract.exe")
        candidates.append(Path(sys.executable).resolve().parent / "tesseract" / "tesseract.exe")
    candidates.extend([
        Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
    ])
    for path in candidates:
        if path.exists():
            pytesseract.pytesseract.tesseract_cmd = str(path)
            tessdata = path.parent / "tessdata"
            if tessdata.exists():
                os.environ.setdefault("TESSDATA_PREFIX", str(tessdata))
            break


def _pick_free_port(default_port: int = 8000) -> int:
    for port in (default_port, 8080, 8765, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return 8000


def main() -> None:
    _configure_tesseract()
    port = _pick_free_port(8000)
    url = f"http://127.0.0.1:{port}"

    def _open_browser() -> None:
        time.sleep(1.2)
        webbrowser.open(url)

    threading.Thread(target=_open_browser, daemon=True).start()
    print(f"DocCraft đang chạy tại {url} — Đóng cửa sổ này để thoát ứng dụng.")

    from backend.app import app

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
