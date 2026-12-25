import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import pytesseract
import uvicorn


def _configure_stdio() -> None:
    """Prevent UnicodeEncodeError when printing Vietnamese text on Windows cp1252 consoles."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _configure_tesseract() -> None:
    """Locate bundled or system Tesseract OCR executable on Windows."""
    candidates = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = Path(sys._MEIPASS)
        candidates.append((meipass / "tesseract" / "tesseract.exe", True))
        candidates.append((Path(sys.executable).resolve().parent / "tesseract" / "tesseract.exe", True))
    candidates.extend([
        (Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"), False),
        (Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"), False),
    ])
    for path, is_bundled in candidates:
        if path.exists():
            pytesseract.pytesseract.tesseract_cmd = str(path)
            tessdata = path.parent / "tessdata"
            if tessdata.exists():
                if is_bundled:
                    os.environ["TESSDATA_PREFIX"] = str(tessdata)
                else:
                    os.environ.setdefault("TESSDATA_PREFIX", str(tessdata))
            break


def _pick_free_port(default_port: int = 8000) -> int:
    env_port = os.environ.get("DOCCRAFT_PORT", "").strip()
    if env_port.isdigit():
        return int(env_port)
    for port in (default_port, 8080, 8765, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return 8000


def main() -> None:
    _configure_stdio()
    _configure_tesseract()
    port = _pick_free_port(8000)
    url = f"http://127.0.0.1:{port}"

    if os.environ.get("DOCCRAFT_NO_BROWSER") != "1":
        def _open_browser() -> None:
            time.sleep(1.2)
            webbrowser.open(url)

        threading.Thread(target=_open_browser, daemon=True).start()
    print(f"DocCraft đang chạy tại {url} — Đóng cửa sổ này để thoát ứng dụng.", flush=True)

    from backend.app import app

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
