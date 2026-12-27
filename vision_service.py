#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Vision Service (Screen Awareness)
Captures fast desktop screenshot, converts to base64 for vision LLM analysis,
and IMMEDIATELY securely deletes temporary screenshot file.
"""

import os
import contextlib
import base64
import time
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Tuple, Any
from config import get_config

try:
    import mss
    HAS_MSS = True
except ImportError:
    mss = None
    HAS_MSS = False

try:
    from PIL import ImageGrab, Image
    HAS_PIL = True
except ImportError:
    ImageGrab = None
    Image = None
    HAS_PIL = False

try:
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtGui import QGuiApplication
    HAS_PYQT = True
except Exception:
    HAS_PYQT = False


def capture_via_portal(dest_path: str, timeout: float = 30.0) -> Optional[str]:
    """
    Wayland-safe screenshot through org.freedesktop.portal.Screenshot.
    GNOME / KDE ask the user for permission once; X11-only grabbers (mss, PIL) return black frames on Wayland.
    Works from a worker thread: the reply signal is received by a local QEventLoop.
    """
    try:
        import uuid
        from urllib.parse import urlparse, unquote
        from PyQt6.QtCore import QObject, QEventLoop, QTimer, QCoreApplication, pyqtSlot
        from PyQt6.QtDBus import QDBusConnection, QDBusMessage
    except Exception:
        return None
    if QCoreApplication.instance() is None:
        return None

    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return None

    class _Receiver(QObject):
        def __init__(self):
            super().__init__()
            self.code = None
            self.uri = None
            self.loop = QEventLoop()

        @pyqtSlot(QDBusMessage)
        def on_response(self, msg):
            args = msg.arguments()
            if args:
                self.code = int(args[0])
            if len(args) >= 2 and self.code == 0 and isinstance(args[1], dict):
                self.uri = args[1].get("uri")
            self.loop.quit()

    def _request(interactive: bool, wait_s: float):
        token = "friday" + uuid.uuid4().hex[:12]
        sender = bus.baseService().lstrip(":").replace(".", "_")
        expected_handle = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        rx = _Receiver()
        iface = ("org.freedesktop.portal.Desktop", "org.freedesktop.portal.Request", "Response")
        bus.connect(iface[0], expected_handle, iface[1], iface[2], rx.on_response)

        call = QDBusMessage.createMethodCall(
            "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Screenshot", "Screenshot",
        )
        call.setArguments(["", {"handle_token": token, "interactive": interactive}])
        reply = bus.call(call)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            print(f"[Vision Portal Notice]: {reply.errorMessage()}")
            return None, None

        reply_args = reply.arguments()
        if reply_args:
            h = reply_args[0]
            handle = h.path() if hasattr(h, "path") else str(h)
            if handle != expected_handle:
                bus.connect(iface[0], handle, iface[1], iface[2], rx.on_response)

        QTimer.singleShot(int(wait_s * 1000), rx.loop.quit)
        rx.loop.exec()
        return rx.code, rx.uri

    # Non-interactive first; GNOME answers 2 for apps without a stored permission,
    # then its own screenshot UI lets the user confirm the capture.
    code, uri = _request(False, 10.0)
    if not uri and code is not None and code != 1:
        code, uri = _request(True, max(timeout, 60.0))

    if not uri:
        return None
    src = Path(unquote(urlparse(rx.uri).path))
    if not src.exists():
        return None
    try:
        shutil.copyfile(src, dest_path)
        src.unlink()
    except Exception as e:
        print(f"[Vision Portal Copy Notice]: {e}")
        return None
    return dest_path


def _is_wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"


PRIVATE_SCREENSHOT_DIR = Path.home() / ".cache" / "friday-assistant" / "zrzuty"


class VisionService:
    def __init__(self):
        self.config = get_config()
        configured = str(self.config.vision.screenshot_dir or "")
        if not configured or configured.startswith("/tmp/"):
            # /tmp is shared by every account and sandboxed app — screenshots show the whole desktop
            configured = str(PRIVATE_SCREENSHOT_DIR)
        self.screenshot_dir = Path(configured).expanduser()
        self.screenshot_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with contextlib.suppress(OSError):
            os.chmod(self.screenshot_dir, 0o700)
        self.secure_delete = self.config.vision.secure_delete

    def capture_screen(self, qt_pixmap: Optional[Any] = None) -> Tuple[Optional[str], Optional[str]]:
        """
        Capture current primary monitor screenshot using robust 4-level fallback.
        Level 1: Native Qt QScreen.grabWindow(0)
        Level 2: System CLI utilities (spectacle, scrot, gnome-screenshot, grim)
        Level 3: mss library
        Level 4: PIL ImageGrab
        Returns tuple: (file_path, base64_image_data)
        """
        timestamp = int(time.time() * 1000)
        file_path = self.screenshot_dir / f"friday_screen_{timestamp}.png"
        
        captured = False

        # 1. Native Qt QScreen grab (Directly inside Qt event loop, avoids display auth crashes)
        if qt_pixmap is not None:
            try:
                qt_pixmap.save(str(file_path), "PNG")
                if file_path.exists() and file_path.stat().st_size > 0:
                    captured = True
            except Exception as e:
                print(f"[Vision QtPixmap Notice]: {e}")

        if not captured and _is_wayland():
            captured = capture_via_portal(str(file_path)) is not None

        # QPixmap is only safe in the GUI thread, and grabWindow(0) is blank on Wayland.
        import threading
        if not captured and HAS_PYQT and not _is_wayland() and threading.current_thread() is threading.main_thread():
            try:
                app = QApplication.instance()
                if app:
                    screen = QGuiApplication.primaryScreen()
                    if screen:
                        pixmap = screen.grabWindow(0)
                        if not pixmap.isNull():
                            pixmap.save(str(file_path), "PNG")
                            if file_path.exists() and file_path.stat().st_size > 0:
                                captured = True
            except Exception as e:
                print(f"[Vision QScreen Notice]: {e}")

        # 2. System CLI screenshot utilities (openSUSE / KDE / GNOME / Wayland native)
        if not captured:
            cli_tools = [
                ("spectacle", ["spectacle", "-b", "-n", "-o", str(file_path)]),
                ("scrot", ["scrot", str(file_path)]),
                ("gnome-screenshot", ["gnome-screenshot", "-f", str(file_path)]),
                ("grim", ["grim", str(file_path)])
            ]
            for tool_name, cmd in cli_tools:
                if shutil.which(tool_name):
                    try:
                        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                        if res.returncode == 0 and file_path.exists() and file_path.stat().st_size > 0:
                            captured = True
                            break
                    except Exception as e:
                        print(f"[Vision CLI {tool_name} Notice]: {e}")

        # 3. Try mss for fast cross-platform screenshot
        if not captured and HAS_MSS and not _is_wayland():
            try:
                with mss.MSS() as sct:
                    monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                    sct_img = sct.grab(monitor)
                    mss.tools.to_png(sct_img.rgb, sct_img.size, output=str(file_path))
                    if file_path.exists() and file_path.stat().st_size > 0:
                        captured = True
            except Exception as e:
                print(f"[Vision MSS Notice]: {e}")

        # 4. Fallback to PIL ImageGrab
        if not captured and HAS_PIL and ImageGrab and not _is_wayland():
            try:
                img = ImageGrab.grab()
                img.save(str(file_path), "PNG")
                if file_path.exists() and file_path.stat().st_size > 0:
                    captured = True
            except Exception as e:
                print(f"[Vision PIL Notice]: {e}")

        if not captured or not file_path.exists():
            return None, None

        # Convert image to base64 string
        b64_data = None
        try:
            with open(file_path, "rb") as image_file:
                b64_data = base64.b64encode(image_file.read()).decode("utf-8")
        except Exception as e:
            print(f"[Vision B64 Encoding Error]: {e}")

        return str(file_path), b64_data

    def cleanup_screenshot(self, file_path: Optional[str]):
        """Securely remove temporary screenshot file immediately."""
        if not file_path or not self.secure_delete:
            return
        
        p = Path(file_path)
        if p.exists():
            try:
                # Overwrite file content with zeros before unlinking for secure deletion
                file_size = p.stat().st_size
                with open(p, "wb") as f:
                    f.write(b"\x00" * file_size)
                p.unlink()
                print(f"[Vision Security]: Screenshot {p.name} securely wiped and deleted.")
            except Exception as e:
                # Direct deletion fallback
                try:
                    p.unlink()
                except Exception:
                    pass



if __name__ == "__main__":
    v = VisionService()
    path, b64 = v.capture_screen()
    print("Captured screenshot:", path, "B64 Len:", len(b64) if b64 else 0)
    if path:
        v.cleanup_screenshot(path)
