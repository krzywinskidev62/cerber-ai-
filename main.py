import sys
import os
import signal
import atexit
import gc
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from friday import FridayOrchestrator
from friday_ui import FridayWindow, GlobalWindowDragFilter, setup_application_font, HAS_PYQT, QApplication


import traceback

def global_exception_hook(exctype, value, tb):
    error_msg = "".join(traceback.format_exception(exctype, value, tb))
    print(f"\n[CRITICAL ERROR PREVENTED]:\n{error_msg}", file=sys.stderr)
    app = QApplication.instance() if HAS_PYQT else None
    if app:
        try:
            for top_w in app.topLevelWidgets():
                if hasattr(top_w, "show_error_banner"):
                    top_w.show_error_banner(f"Błąd: {value}")
                    break
        except Exception:
            pass

sys.excepthook = global_exception_hook


def main():
    orchestrator = FridayOrchestrator()
    atexit.register(orchestrator.shutdown)

    def _sig_handler(sig, frame):
        print("\n[F.R.I.D.A.Y. GUI] Otrzymano sygnał zamknięcia. Czyste zamykanie zasobów...")
        orchestrator.shutdown()
        app = QApplication.instance()
        if app:
            app.quit()

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)

    if not HAS_PYQT:
        print("[ERR] PyQt6 nie jest zainstalowany w środowisku Python. Wymagany dla trybu GUI.")
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setDesktopFileName("friday-assistant")
    setup_application_font(app)

    global_drag_filter = GlobalWindowDragFilter()
    app.installEventFilter(global_drag_filter)
    window = FridayWindow(orchestrator)
    orchestrator.set_gui(window)
    window.show()

    # Start wake word listener in background if enabled
    try:
        orchestrator.start_wake_word()
    except Exception as e:
        print(f"[Notice WakeWord]: {e}")

    ret = app.exec()

    # Safe resource teardown to prevent SIP dealloc crash (SEGV_MAPERR) on Python 3.13 exit
    try:
        orchestrator.shutdown()
    except Exception:
        pass

    try:
        app.removeEventFilter(global_drag_filter)
    except Exception:
        pass

    try:
        window.close()
        window.deleteLater()
    except Exception:
        pass

    try:
        app.processEvents()
    except Exception:
        pass

    del window
    del global_drag_filter
    orchestrator.gui_window = None
    gc.collect()

    os._exit(ret)


if __name__ == "__main__":
    main()
