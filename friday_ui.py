import re
import sys
import os
import math
import time
import json
import shutil
import threading
import subprocess
import html as html_lib
from pathlib import Path
from typing import Optional

# Auto-setup libgthread symlink & LD_LIBRARY_PATH for PyQt6 on openSUSE
project_dir = Path(__file__).parent.resolve()
env_lib64 = project_dir / "friday_env" / "lib64"
if env_lib64.exists():
    gthread_symlink = env_lib64 / "libgthread-2.0.so.0"
    if not gthread_symlink.exists() and Path("/usr/lib64/libglib-2.0.so.0").exists():
        try:
            gthread_symlink.symlink_to("/usr/lib64/libglib-2.0.so.0")
        except Exception:
            pass

if env_lib64.exists() and str(env_lib64) not in os.environ.get("LD_LIBRARY_PATH", ""):
    os.environ["LD_LIBRARY_PATH"] = str(env_lib64) + ":" + os.environ.get("LD_LIBRARY_PATH", "")
    if "FRIDAY_REEXEC_GTHREAD" not in os.environ:
        os.environ["FRIDAY_REEXEC_GTHREAD"] = "1"
        try:
            os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception:
            pass

try:
    from PyQt6.QtCore import Qt, QTimer, QEvent, pyqtSignal, pyqtProperty, QSize, QPoint, QPointF, QRectF, QRect, QThread, QRunnable, QThreadPool, QObject, QPropertyAnimation, QEasingCurve, QUrl
    from PyQt6.QtGui import QFont, QCursor, QColor, QIcon, QKeySequence, QShortcut, QPainter, QPainterPath, QPen, QBrush, QPixmap, QAction, QFontDatabase, QRadialGradient, QLinearGradient
    from PyQt6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QTextEdit, QLineEdit, QPushButton, QLabel, QFrame, QScrollArea, QStackedWidget,
        QMessageBox, QGraphicsDropShadowEffect, QSizePolicy, QCheckBox,
        QSystemTrayIcon, QMenu, QDialog, QComboBox, QProgressBar, QSizeGrip,
        QSlider, QSpinBox, QFontComboBox, QGridLayout, QListWidget, QListWidgetItem, QPlainTextEdit
    )
    from PyQt6.QtSvg import QSvgRenderer
    HAS_PYQT = True
except Exception:
    HAS_PYQT = False
    QApplication = None



# --- Glassmorphism & iMessage QSS Stylesheet ---
IMESSAGE_GLASS_QSS = """

QFrame#InputContainer {
    background-color: rgba(22, 27, 38, 0.95);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 16px;
}
QFrame#InputContainer:focus-within {
    border: 1px solid #00D2FF;
}
QPushButton.capsuleBtn {
    background-color: rgba(30, 41, 59, 0.7);
    color: #CBD5E1;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 10px;
    padding: 4px 10px;
    min-height: 28px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton.capsuleBtn:hover {
    background-color: rgba(56, 189, 248, 0.2);
    border: 1px solid #38BDF8;
    color: #FFFFFF;
}
QFrame.quickCard {
    background-color: rgba(22, 31, 51, 0.7);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
    min-height: 80px;
}
QFrame.quickCard:hover {
    background-color: rgba(56, 189, 248, 0.15);
    border: 1px solid #38BDF8;
}
QScrollArea#chatScrollArea QScrollBar:vertical {
    background: transparent;
    width: 4px;
    margin: 0px;
}
QScrollArea#chatScrollArea QScrollBar::handle:vertical {
    background: rgba(56, 189, 248, 0.3);
    min-height: 20px;
    border-radius: 2px;
}
QScrollArea#chatScrollArea QScrollBar::handle:vertical:hover {
    background: #00D2FF;
}
QScrollArea#chatScrollArea QScrollBar::add-line:vertical,
QScrollArea#chatScrollArea QScrollBar::sub-line:vertical,
QScrollArea#chatScrollArea QScrollBar::add-page:vertical,
QScrollArea#chatScrollArea QScrollBar::sub-page:vertical {
    height: 0px;
    background: none;
}

QMainWindow, QDialog {
    background: transparent;
}
QWidget#mainContainer {
    background-color: rgba(14, 19, 32, 0.96);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 20px;
}
QFrame#titleBar {
    background-color: rgba(22, 31, 51, 0.85);
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    border-top-left-radius: 20px;
    border-top-right-radius: 20px;
}
QLabel#titleLabel {
    color: #38bdf8;
    font-size: 15px;
    font-weight: 800;
    font-family: -apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', Roboto, sans-serif;
    letter-spacing: 1px;
}
QLabel#statusBadge {
    background-color: rgba(3, 105, 161, 0.4);
    color: #38bdf8;
    border: 1px solid rgba(56, 189, 248, 0.3);
    padding: 4px 12px;
    border-radius: 12px;
    font-size: 11px;
    font-weight: 700;
}
QScrollArea#chatScrollArea {
    background: transparent;
    border: none;
}
QWidget#chatScrollWidget {
    background: transparent;
}
QLineEdit#inputField, QLineEdit.settingsInput {
    background-color: rgba(30, 41, 59, 0.75);
    color: #EDEDED;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 14px;
    padding: 6px 14px;
    min-height: 38px;
    font-size: 13px;
    font-family: -apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', Roboto, sans-serif;
}
QLineEdit#inputField:focus, QLineEdit.settingsInput:focus {
    border: 1px solid #38bdf8;
    background-color: rgba(30, 41, 59, 0.95);
}
QComboBox.settingsCombo, QComboBox {
    background-color: #070D16;
    color: #00D2FF;
    border: 2px solid #00D2FF;
    border-radius: 8px;
    padding: 6px 12px;
    min-height: 38px;
    font-size: 13px;
    font-weight: 700;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 30px;
    border-left: 2px solid #00D2FF;
    background-color: rgba(0, 210, 255, 0.15);
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}
QComboBox::down-arrow {
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #00D2FF;
    margin-left: 2px;
}
QComboBox QAbstractItemView {
    background-color: #070D16;
    color: #00D2FF;
    selection-background-color: #00D2FF;
    selection-color: #070D16;
    border: 2px solid #00D2FF;
    border-radius: 8px;
    padding: 6px;
}
QPushButton.iconBtn {
    background-color: rgba(30, 41, 59, 0.65);
    color: #EDEDED;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 14px;
    padding: 6px 12px;
    min-height: 34px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton.iconBtn:hover {
    background-color: rgba(56, 189, 248, 0.2);
    border: 1px solid #38bdf8;
}
QPushButton#sendBtn {
    background-color: #007aff;
    color: #ffffff;
    border: none;
    border-radius: 16px;
    padding: 6px 16px;
    min-height: 36px;
    font-weight: 700;
}
QPushButton#sendBtn:hover {
    background-color: #0062cc;
}
QPushButton.primaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #007ACC, stop:1 #0098FF);
    color: #ffffff;
    border: none;
    border-radius: 12px;
    padding: 8px 18px;
    min-height: 38px;
    font-weight: 700;
    font-size: 13px;
}
QPushButton.primaryBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #006BB8, stop:1 #0088E5);
}
QProgressBar {
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 8px;
    background-color: rgba(30, 41, 59, 0.5);
    text-align: center;
    color: #f8fafc;
    font-size: 11px;
    min-height: 20px;
}
QProgressBar::chunk {
    background-color: #38bdf8;
    border-radius: 7px;
}
QFrame.settingsCard {
    background-color: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 14px;
    padding: 12px;
}
QCheckBox {
    color: #EDEDED;
    font-size: 12px;
    font-weight: bold;
    spacing: 8px;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid rgba(255, 255, 255, 0.25);
    background-color: rgba(30, 41, 59, 0.6);
}
QCheckBox::indicator:checked {
    background-color: #007aff;
    border: 1px solid #38bdf8;
}
QSlider::groove:horizontal {
    height: 6px;
    background: rgba(30, 41, 59, 0.8);
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #38bdf8;
    border: 2px solid #0ea5e9;
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}
QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0ea5e9, stop:1 #38bdf8);
    border-radius: 3px;
}
QSpinBox {
    background-color: rgba(30, 41, 59, 0.75);
    color: #EDEDED;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 8px;
    padding: 4px 8px;
    min-height: 32px;
    font-size: 13px;
}
QFontComboBox {
    background-color: rgba(30, 41, 59, 0.85);
    color: #38bdf8;
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 12px;
    padding: 6px 14px;
    min-height: 38px;
    font-size: 13px;
    font-weight: 600;
}
"""


if HAS_PYQT:

    def setup_application_font(app: QApplication, family: str = "", size: int = 0):
        """Set high DPI pixmaps and font antialiasing flags globally.
        
        Args:
            family: Font family override. If empty, tries Inter → Segoe UI → Ubuntu.
            size:   Font size pt override. If 0, uses config value or defaults to 10.
        """
        if hasattr(Qt.ApplicationAttribute, "AA_UseHighDpiPixmaps"):
            app.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)

        # Resolve font family
        if not family:
            try:
                from config import get_config
                cfg = get_config()
                family = getattr(cfg.ui, "font_family", "") or ""
                if not size:
                    size = int(getattr(cfg.ui, "font_size", 0) or 0)
            except Exception:
                pass

        if not size or size < 7:
            size = 10

        candidates = [family] if family else ["Inter", "Segoe UI", "Ubuntu", "DejaVu Sans", "Noto Sans"]
        chosen = QFont()
        for candidate in candidates:
            f = QFont(candidate, size)
            f.setStyleHint(QFont.StyleHint.SansSerif)
            if f.exactMatch() or candidate == candidates[-1]:
                chosen = f
                break
        chosen.setPointSize(size)
        chosen.setStyleHint(QFont.StyleHint.SansSerif)
        chosen.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        app.setFont(chosen)


    class QToggleSwitch(QWidget):
        """Custom animated Cyber-Dark Toggle Switch widget."""
        toggled = pyqtSignal(bool)

        def __init__(self, parent=None, checked=False):
            super().__init__(parent)
            self._checked = checked
            self._thumb_position = 1.0 if checked else 0.0
            self.setFixedSize(48, 26)
            self.setCursor(Qt.CursorShape.PointingHandCursor)

            self._anim = QPropertyAnimation(self, b"thumb_position", self)
            self._anim.setDuration(160)

        def isChecked(self) -> bool:
            return self._checked

        def setChecked(self, checked: bool):
            if self._checked != checked:
                self._checked = checked
                self._animate(checked)
                self.toggled.emit(self._checked)

        def _animate(self, checked: bool):
            self._anim.stop()
            self._anim.setStartValue(self._thumb_position)
            self._anim.setEndValue(1.0 if checked else 0.0)
            self._anim.start()

        def get_thumb_position(self) -> float:
            return self._thumb_position

        def set_thumb_position(self, pos: float):
            self._thumb_position = pos
            self.update()

        thumb_position = pyqtProperty(float, get_thumb_position, set_thumb_position)

        def mousePressEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton:
                self.setChecked(not self._checked)
            super().mousePressEvent(event)

        def paintEvent(self, event):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            w, h = float(self.width()), float(self.height())
            radius = h / 2.0

            if self._checked:
                bg_color = QColor(14, 165, 233, 230)
                border_color = QColor(56, 189, 248, 255)
            else:
                bg_color = QColor(30, 41, 59, 180)
                border_color = QColor(255, 255, 255, 30)

            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
            painter.fillPath(path, QBrush(bg_color))
            painter.setPen(QPen(border_color, 1))
            painter.drawPath(path)

            margin = 3.0
            diameter = h - (margin * 2.0)
            x_min = margin
            x_max = w - margin - diameter
            x_pos = x_min + (x_max - x_min) * self._thumb_position

            thumb_color = QColor(255, 255, 255)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(thumb_color))
            painter.drawEllipse(QRectF(x_pos, margin, diameter, diameter))
            painter.end()


    
    
    
    class GlobalWindowDragFilter(QObject):
        """Global application-level event filter for 100% reliable frameless window dragging strictly on header titlebars."""
        def __init__(self, parent=None):
            super().__init__(parent)
            self._click_pos = QPoint()
            self._is_dragging = False
            self._target_win = None

        def eventFilter(self, obj, event):
            # Only trigger window drag if clicking directly on DraggableTitleBar or DraggableHeaderWidget
            is_titlebar = isinstance(obj, (DraggableTitleBar, DraggableHeaderWidget)) or getattr(obj, "_is_drag_handle", False) or (hasattr(obj, "property") and obj.property("is_drag_handle") is True)

            if not is_titlebar and not self._is_dragging:
                return super().eventFilter(obj, event)

            if event.type() == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton and is_titlebar:
                    if hasattr(obj, "window"):
                        win = obj.window()
                        if win and win.isWindow():
                            # Wayland ignores QWidget.move() on top-level windows; let the compositor drag.
                            handle = win.windowHandle()
                            if handle is not None and hasattr(handle, "startSystemMove"):
                                try:
                                    if handle.startSystemMove():
                                        return True
                                except Exception:
                                    pass
                            self._target_win = win
                            self._click_pos = QCursor.pos() - win.pos()
                            self._is_dragging = True
                            return True

            elif event.type() == QEvent.Type.MouseButtonDblClick and is_titlebar:
                win = obj.window() if hasattr(obj, "window") else None
                if win and hasattr(win, "toggle_maximized"):
                    win.toggle_maximized()
                    return True

            elif event.type() == QEvent.Type.MouseMove:
                if self._is_dragging and getattr(self, "_target_win", None) and (event.buttons() & Qt.MouseButton.LeftButton):
                    self._target_win.move(QCursor.pos() - self._click_pos)
                    return True

            elif event.type() == QEvent.Type.MouseButtonRelease:
                if self._is_dragging:
                    self._is_dragging = False
                    if self._target_win and hasattr(self._target_win, "save_window_position"):
                        self._target_win.save_window_position()
                    self._target_win = None
                    return True

            return super().eventFilter(obj, event)


    class WindowDragHandler(QObject):
        """Event filter for header dragging strictly on titlebar handles."""
        def __init__(self, window):
            super().__init__(window)
            self.window = window
            self._is_dragging = False

        def install_recursively(self, widget):
            # No-op to prevent hijacking content child widgets
            pass

        def eventFilter(self, obj, event):
            is_titlebar = isinstance(obj, (DraggableTitleBar, DraggableHeaderWidget)) or getattr(obj, "_is_drag_handle", False)
            if not is_titlebar and not self._is_dragging:
                return super().eventFilter(obj, event)

            if event.type() == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton and is_titlebar:
                    self.window._drag_offset = QCursor.pos() - self.window.pos()
                    self.window._is_dragging = True
                    self._is_dragging = True
                    return True

            elif event.type() == QEvent.Type.MouseMove:
                if self._is_dragging and (event.buttons() & Qt.MouseButton.LeftButton):
                    if hasattr(self.window, "_drag_offset"):
                        self.window.move(QCursor.pos() - self.window._drag_offset)
                    return True

            elif event.type() == QEvent.Type.MouseButtonRelease:
                if self._is_dragging:
                    self._is_dragging = False
                    self.window._is_dragging = False
                    if hasattr(self.window, "save_window_position"):
                        self.window.save_window_position()
                    return True

            return super().eventFilter(obj, event)


    class DraggableTitleBar(QFrame):
        """Header frame: compositor-driven move (Wayland/X11) with a QCursor fallback."""
        def mousePressEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton:
                win = self.window()
                if win:
                    handle = win.windowHandle()
                    if handle is not None and hasattr(handle, "startSystemMove"):
                        try:
                            if handle.startSystemMove():
                                event.accept()
                                return
                        except Exception:
                            pass
                    win._drag_offset = QCursor.pos() - win.pos()
                    win._is_dragging = True
                    event.accept()
                    return
            super().mousePressEvent(event)

        def mouseDoubleClickEvent(self, event):
            win = self.window()
            if win and hasattr(win, "toggle_maximized"):
                win.toggle_maximized()
                event.accept()
                return
            super().mouseDoubleClickEvent(event)

        def mouseMoveEvent(self, event):
            win = self.window()
            if win and getattr(win, '_is_dragging', False) and (event.buttons() & Qt.MouseButton.LeftButton):
                win.move(QCursor.pos() - win._drag_offset)
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            win = self.window()
            if win:
                win._is_dragging = False
                event.accept()
                return
            super().mouseReleaseEvent(event)

    class DraggableHeaderWidget(QWidget):
        """Header widget for HUD mode with direct QCursor dragging."""
        def mousePressEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton:
                win = self.window()
                if win:
                    win._drag_offset = QCursor.pos() - win.pos()
                    win._is_dragging = True
                    event.accept()
                    return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            win = self.window()
            if win and getattr(win, '_is_dragging', False) and (event.buttons() & Qt.MouseButton.LeftButton):
                win.move(QCursor.pos() - win._drag_offset)
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            win = self.window()
            if win:
                win._is_dragging = False
                event.accept()
                return
            super().mouseReleaseEvent(event)


    class FramelessResizeHelper:
        """Provides 8-directional edge/corner resizing and custom dragging for frameless PyQt windows."""
        MARGIN = 6

        def __init__(self, window: QWidget):
            self.window = window
            self.is_resizing = False
            self.is_dragging = False
            self.resize_edges = (False, False, False, False)  # left, right, top, bottom
            self.press_global_pos = QPoint()
            self.press_geo = QRect()
            self.drag_offset = QPoint()
            self.window.setMouseTracking(True)

        def handle_mouse_press(self, event) -> bool:
            if event.button() != Qt.MouseButton.LeftButton:
                return False

            pos = event.position().toPoint()
            w, h = self.window.width(), self.window.height()
            x, y = pos.x(), pos.y()

            left = x <= self.MARGIN
            right = x >= w - self.MARGIN
            top = y <= self.MARGIN
            bottom = y >= h - self.MARGIN

            if left or right or top or bottom:
                handle = self.window.windowHandle()
                if handle is not None and hasattr(handle, "startSystemResize"):
                    edges = Qt.Edge(0)
                    if left:
                        edges |= Qt.Edge.LeftEdge
                    if right:
                        edges |= Qt.Edge.RightEdge
                    if top:
                        edges |= Qt.Edge.TopEdge
                    if bottom:
                        edges |= Qt.Edge.BottomEdge
                    try:
                        if handle.startSystemResize(edges):
                            event.accept()
                            return True
                    except Exception:
                        pass
                self.is_resizing = True
                self.resize_edges = (left, right, top, bottom)
                self.press_global_pos = event.globalPosition().toPoint()
                self.press_geo = QRect(self.window.geometry())
                event.accept()
                return True
            
            # Check if clicking interactive child widget
            child = self.window.childAt(pos)
            if child and isinstance(child, (QLineEdit, QPushButton, QComboBox, QCheckBox, QScrollArea, QTextEdit)):
                return False

            # Native Qt6 Wayland / X11 startSystemMove
            handle = self.window.windowHandle()
            if handle is not None and hasattr(handle, "startSystemMove"):
                try:
                    if handle.startSystemMove():
                        event.accept()
                        return True
                except Exception:
                    pass

            self.is_dragging = True
            self.drag_offset = event.globalPosition().toPoint() - self.window.frameGeometry().topLeft()
            event.accept()
            return True

        def handle_mouse_move(self, event) -> bool:
            pos = event.position().toPoint()
            w, h = self.window.width(), self.window.height()
            x, y = pos.x(), pos.y()

            if self.is_resizing and event.buttons() == Qt.MouseButton.LeftButton:
                delta = event.globalPosition().toPoint() - self.press_global_pos
                left, right, top, bottom = self.resize_edges
                g = QRect(self.press_geo)

                min_w = self.window.minimumWidth() or 380
                min_h = self.window.minimumHeight() or 130

                if left:
                    new_w = max(min_w, g.width() - delta.x())
                    g.setLeft(g.right() - new_w)
                elif right:
                    new_w = max(min_w, g.width() + delta.x())
                    g.setRight(g.left() + new_w)

                if top:
                    new_h = max(min_h, g.height() - delta.y())
                    g.setTop(g.bottom() - new_h)
                elif bottom:
                    new_h = max(min_h, g.height() + delta.y())
                    g.setBottom(g.top() + new_h)

                self.window.setGeometry(g)
                event.accept()
                return True

            elif self.is_dragging and event.buttons() == Qt.MouseButton.LeftButton:
                self.window.move(event.globalPosition().toPoint() - self.drag_offset)
                event.accept()
                return True

            else:
                # Update cursor shape on hover over border edges
                left = x <= self.MARGIN
                right = x >= w - self.MARGIN
                top = y <= self.MARGIN
                bottom = y >= h - self.MARGIN

                if (top and left) or (bottom and right):
                    self.window.setCursor(Qt.CursorShape.SizeFDiagCursor)
                elif (top and right) or (bottom and left):
                    self.window.setCursor(Qt.CursorShape.SizeBDiagCursor)
                elif left or right:
                    self.window.setCursor(Qt.CursorShape.SizeHorCursor)
                elif top or bottom:
                    self.window.setCursor(Qt.CursorShape.SizeVerCursor)
                else:
                    self.window.unsetCursor()

                return False

        def handle_mouse_release(self, event) -> bool:
            if event.button() == Qt.MouseButton.LeftButton:
                self.is_resizing = False
                self.is_dragging = False
                self.window.unsetCursor()
                return True
            return False


    # ── Glass look: logo backdrop + frosted panels ────────────────────────────

    DEFAULT_BACKGROUND = Path(__file__).resolve().parent / "resources" / "krzywinskidev-logo.jpg"
    DEFAULT_MARK = Path(__file__).resolve().parent / "resources" / "krzywinskidev-mark.png"   # K alone, for portrait windows
    GLASS_ACCENT = "#29ABE2"          # light blue of the krzywińskidev.pl logo

    def background_image_path(cfg=None) -> Optional[Path]:
        """ui.background_image from the config, else the bundled krzywińskidev.pl logo."""
        custom = str(getattr(getattr(cfg, "ui", None), "background_image", "") or "").strip()
        for candidate in ([Path(custom).expanduser()] if custom else []) + [DEFAULT_BACKGROUND]:
            if candidate.is_file():
                return candidate
        return None

    class BackdropFrame(QFrame):
        """Window body: the logo, dimmed for legibility, laid out responsively; keeps a blurred copy for GlassFrame.
        Wide window → cover; narrower than the logo → fit to width on the logo's own edge colour (the wordmark is
        never cut); portrait (compact mode) → just the K mark. While the window is being resized a fast preview is
        drawn and the smooth version follows 120 ms after the last resize."""
        RADIUS = 16.0

        def __init__(self, image_path: Optional[Path] = None, dim: float = 0.5, parent=None,
                     mark_path: Optional[Path] = None):
            super().__init__(parent)
            self._dim = max(0.0, min(0.9, float(dim)))
            self._size = QSize()
            self._fast = False
            self.sharp = QPixmap()
            self.blurred = QPixmap()
            self._smooth_timer = QTimer(self)
            self._smooth_timer.setSingleShot(True)
            self._smooth_timer.setInterval(120)
            self._smooth_timer.timeout.connect(self._smooth_now)
            self._load(image_path, mark_path)

        @staticmethod
        def _prepare(path: Optional[Path]):
            """(pixmap capped at 1920 px wide, average edge colour) — the edge colour fills uncovered areas."""
            src = QPixmap(str(path)) if path else QPixmap()
            if src.isNull():
                return QPixmap(), QColor("#0b1424")
            src = src.scaledToWidth(min(src.width(), 1920), Qt.TransformationMode.SmoothTransformation)
            img = src.toImage()
            w, h = img.width(), img.height()
            pts = [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3), (w // 2, 2), (w // 2, h - 3), (2, h // 2), (w - 3, h // 2)]
            cols = [img.pixelColor(x, y) for x, y in pts]
            edge = QColor(sum(c.red() for c in cols) // len(cols), sum(c.green() for c in cols) // len(cols),
                          sum(c.blue() for c in cols) // len(cols))
            return src, edge

        def _load(self, image_path: Optional[Path], mark_path: Optional[Path] = None):
            self._src, self._edge = self._prepare(image_path)
            self._mark, self._mark_edge = self._prepare(mark_path)

        def set_image(self, image_path: Optional[Path], dim: Optional[float] = None, mark_path: Optional[Path] = None):
            self._load(image_path, mark_path)
            if dim is not None:
                self._dim = max(0.0, min(0.9, float(dim)))
            self._size = QSize()
            self.update()

        def _layout_image(self, w: int, h: int):
            """(pixmap, target rect, fill colour) for the current window shape."""
            aspect = w / max(1, h)
            if aspect < 0.95 and not self._mark.isNull():           # portrait / compact: the K mark alone
                side = int(min(w * 0.78, h * 0.55))
                rect = QRect((w - side) // 2, int(h * 0.42 - side / 2), side, side)
                return self._mark, rect, self._mark_edge
            src = self._src
            if src.isNull():
                return src, QRect(), self._edge
            img_aspect = src.width() / max(1, src.height())
            if aspect >= img_aspect * 0.85:                          # wide enough: cover (crops plain margins only)
                scale = max(w / src.width(), h / src.height())
            else:                                                     # narrower: fit the whole wordmark in
                scale = w / src.width()
            sw, sh = int(src.width() * scale), int(src.height() * scale)
            return src, QRect((w - sw) // 2, (h - sh) // 2, sw, sh), self._edge

        def _rebuild(self):
            size = self.size()
            self._size = size
            w, h = max(1, size.width()), max(1, size.height())
            mode = Qt.TransformationMode.FastTransformation if self._fast else Qt.TransformationMode.SmoothTransformation
            pix, rect, fill = self._layout_image(w, h)
            base = QPixmap(w, h)
            base.fill(fill)
            p = QPainter(base)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, not self._fast)
            if not pix.isNull() and rect.isValid():
                p.drawPixmap(rect.topLeft(), pix.scaled(rect.size(), Qt.AspectRatioMode.IgnoreAspectRatio, mode))
            # dim + vignette: white text and glass must stay readable on a light logo
            a = int(255 * self._dim)
            veil = QLinearGradient(0, 0, 0, h)
            veil.setColorAt(0.0, QColor(8, 16, 30, min(255, a + 60)))
            veil.setColorAt(0.45, QColor(8, 16, 30, a))
            veil.setColorAt(1.0, QColor(8, 16, 30, min(255, a + 80)))
            p.fillRect(0, 0, w, h, veil)
            vignette = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.75)
            vignette.setColorAt(0.55, QColor(0, 0, 0, 0))
            vignette.setColorAt(1.0, QColor(0, 0, 0, 110))
            p.fillRect(0, 0, w, h, vignette)
            p.end()
            self.sharp = base
            # cheap frosted blur: shrink hard, enlarge smoothly (one pass less while resizing)
            small = base.scaled(max(1, w // 18), max(1, h // 18), Qt.AspectRatioMode.IgnoreAspectRatio, mode)
            if not self._fast:
                small = small.scaled(max(1, w // 6), max(1, h // 6), Qt.AspectRatioMode.IgnoreAspectRatio, mode)
            self.blurred = small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)

        def resizeEvent(self, event):
            super().resizeEvent(event)
            self._size = QSize()
            if self.sharp.isNull():
                return                       # first layout: build the smooth version right away
            self._fast = True
            self._smooth_timer.start()

        def _smooth_now(self):
            self._fast = False
            self._size = QSize()
            self.update()
            for glass in self.findChildren(GlassFrame):   # they paint from the blurred copy
                glass.update()

        def ensure_ready(self):
            if self._size != self.size():
                self._rebuild()

        def paintEvent(self, event):
            self.ensure_ready()
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)
            p.setClipPath(path)
            p.drawPixmap(0, 0, self.sharp)
            p.setClipping(False)
            pen = QPen(QColor(255, 255, 255, 60))
            pen.setWidthF(1.0)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            p.end()

    class GlassFrame(QFrame):
        """Frosted glass: paints the blurred backdrop that is behind it, a light tint and a thin white rim."""

        def __init__(self, parent=None, radius: float = 14.0, tint=(255, 255, 255, 26), border_alpha: int = 70):
            super().__init__(parent)
            self.radius = radius
            self.tint = QColor(*tint)
            self.border_alpha = border_alpha
            self._backdrop: Optional["BackdropFrame"] = None

        def set_tint(self, rgba):
            self.tint = QColor(*rgba)
            self.update()

        def _find_backdrop(self) -> Optional["BackdropFrame"]:
            if self._backdrop is None:
                w = self.parentWidget()
                while w is not None and not isinstance(w, BackdropFrame):
                    w = w.parentWidget()
                self._backdrop = w
            return self._backdrop

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            path = QPainterPath()
            path.addRoundedRect(r, self.radius, self.radius)
            p.setClipPath(path)
            backdrop = self._find_backdrop()
            if backdrop is not None:
                backdrop.ensure_ready()
                if not backdrop.blurred.isNull():
                    origin = self.mapTo(backdrop, QPoint(0, 0))
                    p.drawPixmap(QRect(0, 0, self.width(), self.height()), backdrop.blurred,
                                 QRect(origin.x(), origin.y(), self.width(), self.height()))
            p.fillRect(self.rect(), self.tint)
            shine = QLinearGradient(0, 0, 0, self.height())
            shine.setColorAt(0.0, QColor(255, 255, 255, 22))
            shine.setColorAt(0.35, QColor(255, 255, 255, 0))
            p.fillRect(self.rect(), shine)
            p.setClipping(False)
            pen = QPen(QColor(255, 255, 255, self.border_alpha))
            pen.setWidthF(1.0)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            p.end()

    class StatusLineWidget(QWidget):
        """Top-centre status line from the mockup: text with thin rules fading out on both sides."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self._text = "F.R.I.D.A.Y. — Status operacyjny: w normie."
            self._color = QColor(226, 240, 255)
            self.setMinimumHeight(30)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        def set_text(self, text: str, color: str = "#E2F0FF"):
            self._text = text
            self._color = QColor(color)
            self.update()

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            f = QFont(self.font())
            f.setPointSizeF(max(9.0, f.pointSizeF() * 1.12))
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
            p.setFont(f)
            fm = p.fontMetrics()
            w, h = self.width(), self.height()
            text = self._text
            if fm.horizontalAdvance(text) > w - 12:   # narrow (compact mode): the brand is already on the left
                text = text.split(" — ", 1)[-1]
                text = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0, w - 12))
            tw = fm.horizontalAdvance(text)
            cx, cy = w / 2.0, h / 2.0
            p.setPen(self._color)
            p.drawText(QRectF(0, 0, w, h), int(Qt.AlignmentFlag.AlignCenter), text)
            gap, span = 18.0, min(260.0, max(0.0, (w - tw) / 2.0 - 30.0))
            for sign in (-1, 1):
                x0 = cx + sign * (tw / 2.0 + gap)
                x1 = x0 + sign * span
                g = QLinearGradient(x0, cy, x1, cy)
                g.setColorAt(0.0, QColor(255, 255, 255, 120))
                g.setColorAt(1.0, QColor(255, 255, 255, 0))
                pen = QPen(QBrush(g), 1.0)
                p.setPen(pen)
                for dy in (-5.0, 5.0):
                    p.drawLine(QPointF(x0, cy + dy), QPointF(x1, cy + dy))
            p.end()

    class CentralAiCoreOrbWidget(QWidget):
        """A.I. Core from the mockup: a six-pointed wire-frame star breathing inside a ring, flanked by arcs.
        Colour follows the assistant state (set_state)."""
        def __init__(self, parent=None, size: int = 0):
            super().__init__(parent)
            if size:
                self.setFixedSize(size, size)
            else:
                self.setMinimumSize(200, 200)
                self.setMaximumSize(320, 320)
            self.angle = 0.0
            self.pulse_phase = 0.0
            self.state = "ONLINE"

            self.timer = QTimer(self)
            self.timer.timeout.connect(self._animate)
            self.timer.start(40)

        def set_state(self, state: str):
            self.state = state.upper()
            self.update()

        STATE_COLORS = {
            "ONLINE": (150, 214, 255),
            "LISTENING": (110, 231, 183),
            "THINKING": (252, 211, 77),
            "SPEAKING": (216, 180, 254),
            "OFFLINE": (252, 165, 165),
        }

        def _animate(self):
            if not self.isVisible():
                return
            busy = self.state in ("THINKING", "LISTENING", "SPEAKING")
            self.angle = (self.angle + (0.9 if busy else 0.35)) % 360.0
            self.pulse_phase += 0.11 if busy else 0.05
            if self.pulse_phase > math.pi * 2:
                self.pulse_phase -= math.pi * 2
            self.update()

        def _c(self, alpha: int) -> QColor:
            r, g, b = self.STATE_COLORS.get(self.state, self.STATE_COLORS["ONLINE"])
            return QColor(r, g, b, max(0, min(255, alpha)))

        def _star_path(self, radius: float, depth: float, twist: float, phase: float, steps: int) -> QPainterPath:
            path = QPainterPath()
            for i in range(steps + 1):
                t = 2.0 * math.pi * i / steps
                lobe = (0.5 + 0.5 * math.cos(6.0 * (t + phase))) ** 1.7       # six pointed lobes
                r = radius * (0.40 + depth * lobe)
                a = t + twist * math.sin(6.0 * (t + phase))                     # swirl → woven wire look
                pt = QPointF(r * math.cos(a), r * math.sin(a))
                if i == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
            return path

        def paintEvent(self, event):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = float(self.width()), float(self.height())
            cx, cy = w / 2.0, h / 2.0
            radius = min(w, h) / 2.0
            small = radius < 40
            ring_r = radius * (0.70 if not small else 0.92)
            breathe = 1.0 + 0.035 * math.sin(self.pulse_phase)

            # soft glow behind the star
            glow = QRadialGradient(QPointF(cx, cy), ring_r)
            glow.setColorAt(0.0, self._c(70))
            glow.setColorAt(0.6, self._c(18))
            glow.setColorAt(1.0, self._c(0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(glow))
            painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)

            # inner ring
            pen = QPen(QColor(255, 255, 255, 90 if not small else 140))
            pen.setWidthF(1.0 if not small else 1.2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)

            # flanking arcs (left and right), slowly drifting
            if not small:
                drift = 8.0 * math.sin(math.radians(self.angle * 2))
                for k, (scale, span, width, alpha) in enumerate(((0.86, 70, 2.6, 170), (0.95, 46, 1.6, 120), (0.80, 26, 3.4, 200))):
                    rr = radius * scale
                    rect = QRectF(cx - rr, cy - rr, 2 * rr, 2 * rr)
                    pen = QPen(QColor(235, 245, 255, alpha))
                    pen.setWidthF(width)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(pen)
                    offset = (k - 1) * 14.0 + drift
                    for centre in (180.0, 0.0):        # Qt angles: 0° = 3 o'clock, counter-clockwise
                        start = centre - span / 2.0 + offset
                        painter.drawArc(rect, int(start * 16), int(span * 16))

            # the woven star
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(self.angle * 0.25)
            star_r = ring_r * 0.92 * breathe
            curves = 7 if small else 16
            steps = 72 if small else 180
            for i in range(curves):
                f = i / max(1, curves - 1)
                phase = (f - 0.5) * 0.10 + 0.02 * math.sin(self.pulse_phase + i)
                twist = 0.10 + 0.22 * math.sin(self.pulse_phase * 0.7 + f * math.pi)
                depth = 0.52 + 0.10 * math.cos(self.pulse_phase + f * 2 * math.pi)
                pen = QPen(self._c(int(70 + 90 * (1 - abs(f - 0.5) * 2))))
                pen.setWidthF(0.7 if not small else 0.9)
                painter.setPen(pen)
                painter.drawPath(self._star_path(star_r, depth, twist, phase, steps))
            # bright heart
            heart = QRadialGradient(QPointF(0, 0), star_r * 0.35)
            heart.setColorAt(0.0, QColor(255, 255, 255, 150))
            heart.setColorAt(1.0, self._c(0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(heart))
            painter.drawEllipse(QPointF(0, 0), star_r * 0.35, star_r * 0.35)
            painter.restore()
            painter.end()


    class AudioWaveformWidget(QWidget):
        """Dynamic SVG/QPainter soundwave & glowing pulse ring status indicator."""
        def __init__(self, parent=None):
            super().__init__(parent)
            self.state = "ONLINE"  # ONLINE | LISTENING | THINKING | SPEAKING
            self.phase = 0.0
            self.pulse_scale = 1.0
            self.pulse_growing = True

            self.timer = QTimer(self)
            self.timer.timeout.connect(self.update_animation)
            self.timer.start(25)  # ~40 FPS animation loop

            self.setMinimumSize(100, 36)
            self.setMaximumHeight(40)

        def set_state(self, state: str):
            self.state = state.upper()
            self.update()

        def update_animation(self):
            self.phase += 0.12
            if self.phase > math.pi * 2:
                self.phase -= math.pi * 2

            if self.pulse_growing:
                self.pulse_scale += 0.02
                if self.pulse_scale >= 1.3:
                    self.pulse_growing = False
            else:
                self.pulse_scale -= 0.02
                if self.pulse_scale <= 0.85:
                    self.pulse_growing = True

            self.update()

        def paintEvent(self, event):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            w = self.width()
            h = self.height()
            cy = h / 2.0

            if self.state in ["LISTENING", "SPEAKING"]:
                pen_color = QColor(56, 189, 248) if self.state == "LISTENING" else QColor(168, 85, 247)
                pen = QPen(pen_color, 2.5)
                painter.setPen(pen)

                path = QPainterPath()
                path.moveTo(0, cy)

                num_points = 50
                amplitude = 12.0 if self.state == "LISTENING" else 8.0
                frequency = 0.15

                for i in range(num_points + 1):
                    x = (w / num_points) * i
                    y = cy + math.sin(x * frequency + self.phase) * amplitude * math.sin(i / num_points * math.pi)
                    path.lineTo(x, y)

                painter.drawPath(path)

            elif self.state == "THINKING":
                cx = w / 2.0
                r = 10.0 * self.pulse_scale
                
                glow_color = QColor(245, 158, 11, 80)
                painter.setBrush(QBrush(glow_color))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPoint(int(cx), int(cy)), int(r + 6), int(r + 6))

                core_color = QColor(245, 158, 11)
                painter.setBrush(QBrush(core_color))
                painter.drawEllipse(QPoint(int(cx), int(cy)), int(r), int(r))

            else:  # ONLINE / IDLE
                pen = QPen(QColor(56, 189, 248, 120), 1.5)
                painter.setPen(pen)
                path = QPainterPath()
                path.moveTo(0, cy)
                for i in range(41):
                    x = (w / 40.0) * i
                    y = cy + math.sin(x * 0.08 + self.phase * 0.5) * 3.0
                    path.lineTo(x, y)
                painter.drawPath(path)


    CODE_FONT = "'JetBrains Mono', 'Fira Code', 'DejaVu Sans Mono', monospace"
    _TOOL_CALL_RE = re.compile(r'<tool_call>\s*(.*?)\s*</tool_call>', re.DOTALL)
    _FILE_WRITE_TOOL_RE = re.compile(
        r'\{\s*"(?:tool_name|name)"\s*:\s*"(?:write_file|write_workspace_file|create_file|tool_write_file)"'
    )
    _FENCE_RE = re.compile(r'```[ \t]*([\w+#.\-]*)[^\n]*\n(.*?)(```|\Z)', re.DOTALL)
    _HTML_HINT_RE = re.compile(
        r'</?(?:b|i|u|s|br|code|pre|p|div|span|a|table|tr|td|ul|ol|li|h[1-6]|small|strong|em)\b[^>]*>',
        re.IGNORECASE,
    )

    def _pl_lines(n: int) -> str:
        if n == 1:
            return "1 linia"
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return f"{n} linie"
        return f"{n} linii"

    def _chip_html(label: str) -> str:
        return (
            f'<span style="background-color:#10243a; color:#7dd3fc; font-size:11px;">'
            f'&nbsp;{html_lib.escape(label)}&nbsp;</span>'
        )

    def _describe_tool(raw_json: str) -> str:
        try:
            data = json.loads(raw_json)
        except Exception:
            return "⚙️ Wywołanie narzędzia"
        name = data.get("name") or data.get("tool_name") or "narzędzie"
        args = data.get("arguments") or data.get("args") or {}
        if not isinstance(args, dict):
            args = {}
        detail = args.get("command") or args.get("path") or args.get("file_path") or args.get("query") or ""
        detail = str(detail).replace("\n", " ")
        if len(detail) > 70:
            detail = detail[:67] + "…"
        return f"⚙️ {name}" + (f": {detail}" if detail else "")

    def _md_inline(s: str) -> str:
        """Inline Markdown on an already HTML-escaped line."""
        codes = []

        def keep_code(m):
            codes.append(m.group(1))
            return f"\x01{len(codes) - 1}\x01"

        s = re.sub(r'`([^`\n]+)`', keep_code, s)
        s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
        s = re.sub(r'__(.+?)__', r'<b>\1</b>', s)
        s = re.sub(r'(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])', r'<i>\1</i>', s)
        s = re.sub(r'~~(.+?)~~', r'<s>\1</s>', s)
        s = re.sub(r'\[([^\]]+)\]\((https?://[^)\s]+)\)', r'<a href="\2" style="color:#38bdf8;">\1</a>', s)
        s = re.sub(r'(?<![">=])(https?://[^\s<]+)', r'<a href="\1" style="color:#38bdf8;">\1</a>', s)
        return re.sub(
            r'\x01(\d+)\x01',
            lambda m: (
                f'<span style="background-color:#1b2536; color:#7dd3fc; font-family:{CODE_FONT};">'
                f'&nbsp;{codes[int(m.group(1))]}&nbsp;</span>'
            ),
            s,
        )

    def render_markdown(text: str) -> str:
        """Small Markdown → Qt rich-text converter (headings, lists, tables, quotes, inline styles)."""
        out = []
        para = []
        list_tag = None
        table_rows = []

        def flush_para():
            if para:
                out.append('<p style="margin-top:0px; margin-bottom:6px;">' + "<br>".join(_md_inline(l) for l in para) + "</p>")
                para.clear()

        def close_list():
            nonlocal list_tag
            if list_tag:
                out.append(f"</{list_tag}>")
                list_tag = None

        def flush_table():
            if not table_rows:
                return
            rows_html = []
            for i, cells in enumerate(table_rows):
                tag = "th" if i == 0 else "td"
                bg = ' bgcolor="#131d2e"' if i == 0 else ""
                rows_html.append("<tr>" + "".join(f"<{tag}{bg}>{_md_inline(c)}</{tag}>" for c in cells) + "</tr>")
            out.append(
                '<table cellspacing="0" cellpadding="5" border="1" '
                'style="border-color:#1e293b; border-collapse:collapse; margin-bottom:8px;">'
                + "".join(rows_html) + "</table>"
            )
            table_rows.clear()

        for raw in text.split("\n"):
            line = html_lib.escape(raw, quote=False)
            stripped = line.strip()

            if re.match(r'^\|.*\|$', stripped):
                flush_para()
                close_list()
                if re.match(r'^\|[\s:|\-]+\|$', stripped):
                    continue
                table_rows.append([c.strip() for c in stripped.strip("|").split("|")])
                continue
            flush_table()

            if not stripped:
                flush_para()
                close_list()
                continue

            m = re.match(r'^(#{1,6})\s+(.*)$', stripped)
            if m:
                flush_para()
                close_list()
                size = {1: 17, 2: 15, 3: 14}.get(len(m.group(1)), 13)
                out.append(
                    f'<p style="margin-top:6px; margin-bottom:4px; font-size:{size}px; font-weight:700; color:#f8fafc;">'
                    f"{_md_inline(m.group(2))}</p>"
                )
                continue

            if re.match(r'^(-{3,}|\*{3,}|_{3,})$', stripped):
                flush_para()
                close_list()
                out.append('<hr style="background-color:#1e293b;">')
                continue

            bullet = re.match(r'^[-*•+]\s+(.*)$', stripped)
            number = re.match(r'^(\d+)[.)]\s+(.*)$', stripped)
            if bullet or number:
                flush_para()
                wanted = "ul" if bullet else "ol"
                if list_tag != wanted:
                    close_list()
                    out.append(f'<{wanted} style="margin-top:0px; margin-bottom:6px; -qt-list-indent:1;">')
                    list_tag = wanted
                item = bullet.group(1) if bullet else number.group(2)
                out.append(f'<li style="margin-bottom:2px;">{_md_inline(item)}</li>')
                continue

            quote = re.match(r'^&gt;\s?(.*)$', stripped)
            if quote:
                flush_para()
                close_list()
                out.append(f'<p style="margin-left:10px; margin-bottom:6px; color:#94a3b8;"><i>{_md_inline(quote.group(1))}</i></p>')
                continue

            if list_tag:
                close_list()
            para.append(stripped)

        flush_para()
        close_list()
        flush_table()
        return "".join(out)

    import functools

    @functools.lru_cache(maxsize=256)
    def _highlight_code(lang: str, code: str) -> str:
        try:
            from pygments import highlight
            from pygments.lexers import get_lexer_by_name, TextLexer
            from pygments.formatters import HtmlFormatter
            try:
                lexer = get_lexer_by_name(lang) if lang else TextLexer()
            except Exception:
                lexer = TextLexer()
            formatter = HtmlFormatter(style="monokai", noclasses=True, nowrap=True)
            return highlight(code, lexer, formatter).rstrip("\n")
        except Exception:
            return html_lib.escape(code)

    def render_code_block(lang: str, code: str, closed: bool = True) -> str:
        lang = (lang or "").strip().lower()
        code = code.rstrip("\n")
        n = code.count("\n") + 1 if code else 0
        body = _highlight_code(lang, code)
        suffix = "" if closed else "&nbsp;&nbsp;·&nbsp;&nbsp;generowanie…"
        return (
            '<table width="100%" cellspacing="0" cellpadding="0" bgcolor="#0a101c" '
            'style="margin-top:4px; margin-bottom:8px;">'
            f'<tr><td bgcolor="#131d2e" style="padding:5px 10px; font-size:10px; color:#94a3b8;">'
            f'<span style="color:#38bdf8; font-weight:700;">{html_lib.escape((lang or "kod").upper())}</span>'
            f"&nbsp;&nbsp;·&nbsp;&nbsp;{_pl_lines(n)}{suffix}</td></tr>"
            f'<tr><td style="padding:8px 10px;"><pre style="margin:0px; white-space:pre-wrap; '
            f'font-family:{CODE_FONT}; font-size:12px; color:#e2e8f0;">{body}</pre></td></tr></table>'
        )

    def render_assistant_html(text: str) -> str:
        """Render an LLM answer: hide raw tool-call JSON behind chips, then Markdown + code cards."""
        chips = []

        def chip(label: str) -> str:
            chips.append(label)
            return f"\x00{len(chips) - 1}\x00"

        text = _TOOL_CALL_RE.sub(lambda m: chip(_describe_tool(m.group(1))), text)
        decoder = json.JSONDecoder()
        # Models often omit </tool_call>: a complete JSON object after the tag is still a finished call.
        while True:
            open_idx = text.find("<tool_call>")
            if open_idx == -1:
                break
            body_start = open_idx + len("<tool_call>")
            stripped_start = body_start + (len(text[body_start:]) - len(text[body_start:].lstrip()))
            try:
                _obj, end = decoder.raw_decode(text, stripped_start)
                text = text[:open_idx] + chip(_describe_tool(text[stripped_start:end])) + text[end:]
            except Exception:
                text = text[:open_idx] + chip("⚙️ Przygotowuję wywołanie narzędzia…")
                break

        pos = 0
        while True:
            m = _FILE_WRITE_TOOL_RE.search(text, pos)
            if not m:
                break
            try:
                obj, end = decoder.raw_decode(text, m.start())
                args = obj.get("arguments") or obj.get("args") or obj.get("tool_params") or {}
                target = args.get("path") or args.get("filename") or args.get("file_path") or "plik"
                marker = chip(f"📝 Zapis pliku: {target}")
                text = text[:m.start()] + marker + text[end:]
                pos = m.start() + len(marker)
            except Exception:
                text = text[:m.start()] + chip("📝 Generuję plik…")
                break

        parts = []
        pos = 0
        for m in _FENCE_RE.finditer(text):
            parts.append(render_markdown(text[pos:m.start()]))
            parts.append(render_code_block(m.group(1), m.group(2), closed=bool(m.group(3))))
            pos = m.end()
        parts.append(render_markdown(text[pos:]))
        out = "".join(parts)
        return re.sub(r"\x00(\d+)\x00", lambda mm: _chip_html(chips[int(mm.group(1))]), out)

    def _style_inline_html(text: str) -> str:
        if "<pre" not in text and "<br" not in text:
            text = text.replace("\n", "<br>")
        text = text.replace(
            "<pre>", f'<pre style="margin:4px 0px 0px 0px; white-space:pre-wrap; font-family:{CODE_FONT}; font-size:11px;">'
        )
        return text.replace("<code>", f'<code style="font-family:{CODE_FONT}; color:#7dd3fc;">')

    # glass bubbles: "tint" is painted over the blurred logo backdrop (RGBA)
    BUBBLE_THEMES = {
        "user": {"tint": (41, 140, 226, 120), "border": 110, "sender": "#E0F2FE", "text": "#ffffff"},
        "assistant": {"tint": (12, 22, 40, 120), "border": 80, "sender": "#9BD8FF", "text": "#F1F5F9"},
        "danger": {"tint": (127, 29, 29, 140), "border": 90, "sender": "#FCA5A5", "text": "#FEE2E2"},
        "knowledge": {"tint": (76, 29, 149, 120), "border": 80, "sender": "#D8B4FE", "text": "#F3E8FF"},
        "terminal": {"tint": (3, 8, 14, 175), "border": 60, "sender": "#6EE7B7", "text": "#D1FAE5"},
        "system": {"tint": (12, 22, 40, 100), "border": 60, "sender": "#CBD5E1", "text": "#E2E8F0"},
    }
    SENDER_THEME = {
        "Użytkownik": "user", "GŁOS": "user", "F.R.I.D.A.Y.": "assistant",
        "WIADOMOŚCI": "assistant", "OKNA": "assistant", "MEDIA": "assistant",
        "BEZPIECZNIK": "danger", "WERYFIKACJA": "danger",
        "RAG": "knowledge", "SKILL": "knowledge", "PAMIĘĆ": "knowledge",
        "TERMINAL": "terminal", "ZYPPER": "terminal", "SYSTEMD": "terminal", "FIREWALL": "terminal", "HEALER": "terminal",
    }
    SENDER_LABELS = {"Użytkownik": "Ty", "GŁOS": "🎙️ Ty (głos)"}

    class ChatBubbleWidget(QWidget):
        """Chat bubble with Markdown rendering and throttled streaming updates."""
        def __init__(self, sender: str, text: str = "", is_html: bool = False, parent=None, streaming: bool = False):
            super().__init__(parent)
            self.sender_name = sender
            self.full_text = text
            self.is_html = is_html
            self.streaming = streaming
            self._render_pending = False
            self.theme_key = SENDER_THEME.get(sender, "system")
            theme = BUBBLE_THEMES[self.theme_key]
            is_user = self.theme_key == "user"

            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            layout = QHBoxLayout(self)
            layout.setContentsMargins(6, 2, 6, 2)
            self._row = layout
            self._wide = False

            self.bubble_frame = GlassFrame(radius=14.0, tint=theme["tint"], border_alpha=theme["border"])
            self.bubble_frame.setObjectName("bubbleFrame")
            self.bubble_frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            bubble_layout = QVBoxLayout(self.bubble_frame)
            bubble_layout.setContentsMargins(14, 9, 14, 11)
            bubble_layout.setSpacing(4)

            label = SENDER_LABELS.get(sender, sender)
            self.sender_lbl = QLabel(f"{label}  ·  {time.strftime('%H:%M')}")
            self.sender_lbl.setObjectName("bubbleSender")

            self.content_lbl = QLabel()
            self.content_lbl.setObjectName("bubbleContent")
            self.content_lbl.setWordWrap(True)
            self.content_lbl.setOpenExternalLinks(True)
            self.content_lbl.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse
            )

            bubble_layout.addWidget(self.sender_lbl)
            bubble_layout.addWidget(self.content_lbl)

            self.bubble_frame.setStyleSheet(f"""
                QLabel#bubbleSender {{
                    color: {theme['sender']};
                    font-size: 10px;
                    font-weight: 700;
                    letter-spacing: 0.5px;
                    background: transparent;
                    border: none;
                }}
                QLabel#bubbleContent {{
                    color: {theme['text']};
                    background: transparent;
                    border: none;
                }}
            """)

            if is_user:
                layout.addStretch(1)
                layout.addWidget(self.bubble_frame)
            else:
                layout.addWidget(self.bubble_frame)
                layout.addStretch(1)

            self._update_display()

        def _display_mode(self) -> str:
            if self.is_html:
                return "html"
            if self.theme_key == "assistant":
                return "markdown"
            if self.theme_key != "user" and _HTML_HINT_RE.search(self.full_text or ""):
                return "html"
            return "plain"

        def _update_display(self):
            text = self.full_text or ""
            if "\\n" in text and "\n" not in text:
                text = text.replace("\\n", "\n").replace("\\t", "    ").replace('\\"', '"')

            mode = self._display_mode()
            if mode == "plain":
                self.content_lbl.setTextFormat(Qt.TextFormat.PlainText)
                self.content_lbl.setText(text.strip())
                self._update_natural_width(text.strip(), rich=False)
                self._set_wide(len(text) > 140)
                return

            self.content_lbl.setTextFormat(Qt.TextFormat.RichText)
            if mode == "markdown":
                rendered = render_assistant_html(text.strip())
                if not rendered and self.streaming:
                    rendered = '<span style="color:#64748b;">● ● ●&nbsp;&nbsp;myślę…</span>'
            else:
                rendered = _style_inline_html(text)
            self.content_lbl.setText(rendered)
            self._update_natural_width(rendered, rich=True)
            # Word-wrapped rich-text labels pick a narrow ideal width; code/tables/long answers need the full bubble.
            self._set_wide(self.streaming or "<pre" in rendered or "<table" in rendered or len(text) > 140)

        def _update_natural_width(self, content: str, rich: bool):
            from PyQt6.QtGui import QTextDocument
            doc = QTextDocument()
            doc.setDefaultFont(self.content_lbl.font())
            if rich:
                doc.setHtml(content)
            else:
                doc.setPlainText(content)
            doc.setTextWidth(-1)
            self._natural_w = int(doc.idealWidth()) + 6
            self._apply_min_width()

        def _apply_min_width(self):
            w = self.width()
            if w > 100:
                ratio = 0.72 if self.theme_key == "user" else 0.86
                cap = int(w * ratio) - 32
                self.content_lbl.setMinimumWidth(max(0, min(getattr(self, "_natural_w", 0), cap)))

        def _set_wide(self, wide: bool):
            if wide == self._wide or self._row.count() < 2:
                return
            self._wide = wide
            frame_idx = self._row.indexOf(self.bubble_frame)
            self._row.setStretch(frame_idx, 1 if wide else 0)
            self._row.setStretch(1 - frame_idx, 0 if wide else 1)

        def append_chunk(self, chunk: str):
            self.full_text += chunk
            if not self.streaming:
                self._update_display()
            elif not self._render_pending:
                self._render_pending = True
                QTimer.singleShot(60, self._flush_render)

        def _flush_render(self):
            self._render_pending = False
            self._update_display()

        def finish_stream(self):
            if self.streaming:
                self.streaming = False
                self._update_display()

        def resizeEvent(self, event):
            super().resizeEvent(event)
            w = event.size().width()
            if w > 100:
                ratio = 0.72 if self.theme_key == "user" else 0.86
                self.bubble_frame.setMaximumWidth(int(w * ratio))
                self._apply_min_width()


    def normalize_model_tag(raw_name: str) -> str:
        if not raw_name:
            return ""
        tag = raw_name.strip().lower()
        tag = re.sub(r'\s*:\s*', ':', tag)
        tag = re.sub(r'([a-zA-Z0-9]+)\s+([a-zA-Z0-9.]+)', r'\1\2', tag)
        tag = tag.replace(" ", "")

        # Fix common user typos & shortenings
        tag = re.sub(r'\bqween\b', 'qwen', tag)
        tag = re.sub(r'\bqwen25\b', 'qwen2.5', tag)
        tag = re.sub(r'\bqwen25:', 'qwen2.5:', tag)
        tag = re.sub(r'\bqwen2:', 'qwen2.5:', tag)
        tag = re.sub(r'\bqwen:', 'qwen2.5:', tag)
        tag = re.sub(r'\bllama3\b', 'llama3.2', tag)
        tag = re.sub(r'\bgemma\b', 'gemma2', tag)
        tag = re.sub(r'\bdeepseek\b', 'deepseek-r1', tag)

        if ":" not in tag:
            tag = f"{tag}:latest"
        return tag

    class SlashPopup(QFrame):
        """'/' suggestions above the prompt: command · arguments · description. Lives inside the window (no separate
        popup window — those are placed unreliably on Wayland)."""
        accepted = pyqtSignal(str)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName("slashPopup")
            self.setStyleSheet(
                "QFrame#slashPopup { background: rgba(10, 18, 32, 0.96); border: 1px solid rgba(41, 171, 226, 0.55);"
                " border-radius: 12px; }"
                "QListWidget { background: transparent; border: none; outline: none; padding: 4px; }"
                "QListWidget::item { border-radius: 8px; padding: 0px; }"
                "QListWidget::item:selected { background: rgba(41, 171, 226, 0.35); }"
                "QListWidget::item:hover { background: rgba(255, 255, 255, 0.07); }")
            lay = QVBoxLayout(self)
            lay.setContentsMargins(4, 4, 4, 4)
            self.list = QListWidget()
            self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.list.itemClicked.connect(lambda it: self.accepted.emit(it.data(Qt.ItemDataRole.UserRole)))
            lay.addWidget(self.list)
            self.hint = QLabel("↑↓ wybierz · Tab/Enter wstaw · Esc zamknij")
            self.hint.setStyleSheet("color: #64748B; font-size: 10px; padding: 2px 8px;")
            lay.addWidget(self.hint)
            self.hide()

        def set_items(self, items) -> None:
            self.list.clear()
            for completion, args, desc in items:
                it = QListWidgetItem()
                it.setData(Qt.ItemDataRole.UserRole, completion)
                lbl = QLabel(f"<span style='color:#7DD3FC;font-weight:700'>{html_lib.escape(completion)}</span>"
                             + (f" <span style='color:#94A3B8'>{html_lib.escape(args)}</span>" if args else "")
                             + f"<br><span style='color:#CBD5E1;font-size:11px'>{html_lib.escape(desc)}</span>")
                lbl.setStyleSheet("background: transparent; padding: 4px 8px;")
                lbl.setWordWrap(False)
                it.setSizeHint(QSize(10, max(44, lbl.sizeHint().height() + 6)))   # bigger UI fonts: no clipped 2nd line
                self.list.addItem(it)
                self.list.setItemWidget(it, lbl)
            self.list.setCurrentRow(0)

        def move_selection(self, step: int) -> None:
            n = self.list.count()
            if n:
                self.list.setCurrentRow((self.list.currentRow() + step) % n)

        def current(self) -> str:
            it = self.list.currentItem()
            return it.data(Qt.ItemDataRole.UserRole) if it else ""

    class _SlashKeys(QObject):
        """Keys for the suggestion popup while it is open: ↑/↓ move, Tab/Enter insert, Esc closes (not 'stop')."""
        KEYS = (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Tab, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape)

        def __init__(self, window):
            super().__init__(window)
            self.w = window

        def eventFilter(self, obj, event):
            popup = getattr(self.w, "slash_popup", None)
            if popup is None or not popup.isVisible():
                return False
            if event.type() == QEvent.Type.ShortcutOverride and event.key() in self.KEYS:
                event.accept()                           # Esc must close the list, not interrupt F.R.I.D.A.Y.
                return True
            if event.type() != QEvent.Type.KeyPress or event.key() not in self.KEYS:
                return False
            key = event.key()
            if key == Qt.Key.Key_Escape:
                popup.hide()
            elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                popup.move_selection(-1 if key == Qt.Key.Key_Up else 1)
            else:
                choice = popup.current()
                typed = self.w.input_field.toPlainText().strip()
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (not choice or choice == typed):
                    popup.hide()
                    return False                         # already complete → Enter sends as usual
                self.w._accept_slash(choice)
            return True

    class PromptTextEdit(QTextEdit):
        send_requested = pyqtSignal()
        files_attached = pyqtSignal(list)     # Ctrl+V of an image, or files dropped / pasted from the file manager

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setPlaceholderText("Zadaj pytanie, poproś o kod lub wydaj polecenie...")
            self.setFrameShape(QFrame.Shape.NoFrame)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setFixedHeight(42)
            self.textChanged.connect(self._adjust_height)
            self.setStyleSheet("""
                QTextEdit {
                    background: transparent;
                    color: #EDEDED;
                    font-size: 13px;
                    font-family: -apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', Roboto, sans-serif;
                    padding: 4px 6px;
                }
            """)

        def _adjust_height(self):
            doc_height = int(self.document().size().height())
            new_height = max(42, min(120, doc_height + 8))
            if self.height() != new_height:
                self.setFixedHeight(new_height)

        def canInsertFromMimeData(self, source):
            return source.hasImage() or source.hasUrls() or super().canInsertFromMimeData(source)

        def insertFromMimeData(self, source):
            from media_service import kind_of
            files = [u.toLocalFile() for u in source.urls() if u.isLocalFile()] if source.hasUrls() else []
            files = [f for f in files if kind_of(f) != "other"]
            if files:
                self.files_attached.emit(files)
                return
            if source.hasImage():
                image = source.imageData()
                folder = Path.home() / ".cache" / "friday-assistant" / "zalaczniki"
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / f"wklejony_{time.strftime('%Y%m%d_%H%M%S')}.png"
                if image is not None and image.save(str(path), "PNG"):
                    self.files_attached.emit([str(path)])
                    return
            super().insertFromMimeData(source)

        def keyPressEvent(self, event):
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    super().keyPressEvent(event)
                else:
                    self.send_requested.emit()
            else:
                super().keyPressEvent(event)

    class _QuickCard(GlassFrame):
        """Glass quick-action card that brightens on hover."""
        IDLE, HOVER = (255, 255, 255, 18), (41, 171, 226, 70)

        def __init__(self, parent=None):
            super().__init__(parent, radius=12.0, tint=self.IDLE, border_alpha=60)

        def enterEvent(self, event):
            self.set_tint(self.HOVER)
            super().enterEvent(event)

        def leaveEvent(self, event):
            self.set_tint(self.IDLE)
            super().leaveEvent(event)

    class HeroDashboard(QWidget):
        """Quick-action cards shown in an empty conversation."""
        action_triggered = pyqtSignal(str)

        CARDS = [
            ("🚀", "Zbuduj stronę WWW", "Stwórz responsywną stronę wizytówkową z HTML, CSS i JS"),
            ("🔍", "Audyt kodu", "Przeanalizuj pliki w bieżącym katalogu roboczym i wskaż błędy"),
            ("⚡", "Stan systemu", "Sprawdź aktualizacje zypper i stan usług systemd"),
            ("🌅", "Briefing", "Zrób briefing: kontrola stanu systemu"),
        ]

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName("HeroDashboard")
            self.setStyleSheet("""
                QWidget#HeroDashboard { background: transparent; }
                QLabel#heroHint { color: #CBD5E1; font-size: 11px; font-weight: 600; letter-spacing: 1px; }
                QLabel#quickTitle { color: #F8FAFC; font-size: 13px; font-weight: 600; background: transparent; border: none; }
                QLabel#quickDesc { color: #CBD5E1; font-size: 11px; background: transparent; border: none; }
            """)

            main_layout = QVBoxLayout(self)
            main_layout.setContentsMargins(10, 4, 10, 8)
            main_layout.setSpacing(8)

            hint = QLabel("SZYBKIE AKCJE")
            hint.setObjectName("heroHint")
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            main_layout.addWidget(hint)

            grid = QGridLayout()
            grid.setSpacing(8)
            self._grid = grid
            self._cards = []
            for i, (icon, title, prompt) in enumerate(self.CARDS):
                card = _QuickCard()
                card.setObjectName("quickCard")
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.setToolTip(prompt)
                card_layout = QVBoxLayout(card)
                card_layout.setContentsMargins(12, 9, 12, 9)

                # one compact row of glass chips (as minimal as the mockup); the full prompt is the tooltip
                card_title = QLabel(f"{icon}  {title}")
                card_title.setObjectName("quickTitle")
                card_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
                card_layout.addWidget(card_title)

                card.mousePressEvent = (lambda p: (lambda e: self.action_triggered.emit(p)))(prompt)
                grid.addWidget(card, 0, i)
                self._cards.append(card)
            main_layout.addLayout(grid)

        def set_compact(self, compact: bool):
            """One row of four chips in the full window, a 2×2 grid in compact mode."""
            cols = 2 if compact else len(self._cards)
            for card in self._cards:
                self._grid.removeWidget(card)
            for i, card in enumerate(self._cards):
                self._grid.addWidget(card, i // cols, i % cols)


    class GlassMessageBox(QDialog):
        """Sleek Glassmorphism Modal Dialog — zero icon/text/button overlap."""
        def __init__(self, parent, title: str, message: str, icon_type: str = "info"):
            super().__init__(parent)
            self.setObjectName("GlassMessageBox")
            self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setMinimumWidth(440)
            self.resize(460, 220)

            main_layout = QVBoxLayout(self)
            main_layout.setContentsMargins(6, 6, 6, 6)

            container = QFrame()
            container.setObjectName("glassModalContainer")
            border_color = {
                "error": "rgba(239, 68, 68, 0.5)",
                "warning": "rgba(245, 158, 11, 0.5)",
                "success": "rgba(34, 197, 94, 0.5)",
            }.get(icon_type, "rgba(255, 255, 255, 0.28)")

            container.setStyleSheet(f"""
                QFrame#glassModalContainer {{
                    background-color: rgba(14, 24, 42, 0.96);
                    border: 1px solid {border_color};
                    border-radius: 16px;
                }}
            """)
            c_layout = QVBoxLayout(container)
            c_layout.setContentsMargins(20, 18, 20, 18)
            c_layout.setSpacing(12)

            # Header with icon & title
            header_layout = QHBoxLayout()
            header_layout.setSpacing(12)

            icon_emoji = {"info": "ℹ️", "success": "✅", "warning": "⚠️", "error": "❌"}.get(icon_type, "ℹ️")
            lbl_icon = QLabel(icon_emoji)
            lbl_icon.setStyleSheet("font-size: 24px; background: transparent; border: none;")

            lbl_title = QLabel(title)
            lbl_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #F8FAFC; background: transparent; border: none;")

            close_btn = QPushButton("X")
            close_btn.setFixedSize(26, 26)
            close_btn.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.08);
                    color: #F1F5F9;
                    font-size: 13px;
                    font-weight: 500;
                    border: 1px solid rgba(255, 255, 255, 0.22);
                    border-radius: 8px;
                    padding: 0px;
                }
                QPushButton:hover {
                    background: rgba(239, 68, 68, 0.85);
                    color: #FFFFFF;
                    border: none;
                }
            """)
            close_btn.clicked.connect(self.reject)

            header_layout.addWidget(lbl_icon)
            header_layout.addWidget(lbl_title, stretch=1)
            header_layout.addWidget(close_btn)

            c_layout.addLayout(header_layout)

            # Message Body
            lbl_msg = QLabel(message)
            lbl_msg.setWordWrap(True)
            lbl_msg.setStyleSheet("font-size: 13px; color: #E2E8F0; background: transparent; border: none; padding: 4px 0;")
            c_layout.addWidget(lbl_msg, stretch=1)

            # Button bar
            btn_layout = QHBoxLayout()
            btn_layout.addStretch()

            btn_ok = QPushButton("OK")
            btn_ok.setFixedSize(110, 36)
            btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_ok.setDefault(True)
            btn_ok.setStyleSheet("""
                QPushButton {
                    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1E63B6, stop:1 #29ABE2);
                    color: #FFFFFF; font-weight: 700; font-size: 13px;
                    border: 1px solid rgba(255, 255, 255, 0.35); border-radius: 10px;
                }
                QPushButton:hover { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2575D0, stop:1 #47BCF0); }
            """)
            btn_ok.clicked.connect(self.accept)
            btn_layout.addWidget(btn_ok)

            c_layout.addLayout(btn_layout)
            main_layout.addWidget(container)

        @classmethod
        def show_info(cls, parent, title: str, message: str):
            dialog = cls(parent, title, message, icon_type="info")
            return dialog.exec()

        @classmethod
        def show_success(cls, parent, title: str, message: str):
            dialog = cls(parent, title, message, icon_type="success")
            return dialog.exec()

        @classmethod
        def show_warning(cls, parent, title: str, message: str):
            dialog = cls(parent, title, message, icon_type="warning")
            return dialog.exec()

        @classmethod
        def show_critical(cls, parent, title: str, message: str):
            dialog = cls(parent, title, message, icon_type="error")
            return dialog.exec()


    class GlassConfirmationDialog(QDialog):
        """Frameless confirmation modal for safety prompts."""
        def __init__(self, parent, title: str, command: str, reason: str):
            super().__init__(parent)
            self.setObjectName("GlassConfirmationDialog")
            self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setMinimumWidth(480)
            self.resize(500, 240)

            main_layout = QVBoxLayout(self)
            main_layout.setContentsMargins(6, 6, 6, 6)

            container = QFrame()
            container.setObjectName("confirmContainer")
            container.setStyleSheet("""
                QFrame#confirmContainer {
                    background-color: rgba(14, 24, 42, 0.96);
                    border: 1px solid rgba(239, 68, 68, 0.4);
                    border-radius: 16px;
                }
            """)
            c_layout = QVBoxLayout(container)
            c_layout.setContentsMargins(20, 18, 20, 18)
            c_layout.setSpacing(12)

            # Title bar
            title_h = QHBoxLayout()
            lbl_icon = QLabel("🛡️")
            lbl_icon.setStyleSheet("font-size: 22px; background: transparent; border: none;")
            lbl_title = QLabel(title)
            lbl_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #F87171; background: transparent; border: none;")
            title_h.addWidget(lbl_icon)
            title_h.addWidget(lbl_title, stretch=1)
            c_layout.addLayout(title_h)

            # Command preview box
            cmd_box = QFrame()
            cmd_box.setObjectName("cmdBox")
            cmd_box.setStyleSheet("QFrame#cmdBox { background-color: rgba(8, 16, 30, 0.6); border: 1px solid rgba(255, 255, 255, 0.18); border-radius: 10px; }")
            cmd_layout = QVBoxLayout(cmd_box)
            cmd_layout.setContentsMargins(12, 10, 12, 10)
            cmd_style = "font-family: monospace; font-size: 12px; color: #7DD3FC; background: transparent; border: none;"
            if len(command) > 300 or command.count("\n") > 6:
                # long text (a skill's code, a long command): all of it, scrollable — nothing may hide past the edge
                lbl_cmd = QPlainTextEdit(command)
                lbl_cmd.setReadOnly(True)
                lbl_cmd.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
                lbl_cmd.setMinimumWidth(560)
                lbl_cmd.setFixedHeight(320)
            else:
                lbl_cmd = QLabel(command)
                lbl_cmd.setTextFormat(Qt.TextFormat.PlainText)
                lbl_cmd.setWordWrap(True)
                lbl_cmd.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl_cmd.setStyleSheet(cmd_style)
            cmd_layout.addWidget(lbl_cmd)
            c_layout.addWidget(cmd_box)

            # Reason
            lbl_reason = QLabel(f"Przyczyna: {reason}")
            lbl_reason.setWordWrap(True)
            lbl_reason.setStyleSheet("font-size: 11px; color: #94A3B8; font-style: italic;")
            c_layout.addWidget(lbl_reason)

            # Buttons (Tak / Nie)
            btn_h = QHBoxLayout()
            btn_h.addStretch()

            btn_no = QPushButton("Anuluj (Nie)")
            btn_no.setFixedSize(120, 36)
            btn_no.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_no.setDefault(True)
            btn_no.setStyleSheet("""
                QPushButton {
                    background-color: rgba(255, 255, 255, 0.08);
                    color: #E2E8F0; font-weight: 500;
                    border: 1px solid rgba(255, 255, 255, 0.24); border-radius: 9px;
                }
                QPushButton:hover { background-color: rgba(255, 255, 255, 0.18); border-color: rgba(255, 255, 255, 0.55); color: #FFFFFF; }
            """)
            btn_no.clicked.connect(self.reject)

            btn_yes = QPushButton("Uruchom (Tak)")
            btn_yes.setFixedSize(130, 36)
            btn_yes.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_yes.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ef4444, stop:1 #dc2626);
                    color: #ffffff;
                    font-weight: bold;
                    border-radius: 8px;
                    border: none;
                }
                QPushButton:hover {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #f87171, stop:1 #ef4444);
                }
            """)
            btn_yes.clicked.connect(self.accept)

            btn_h.addWidget(btn_no)
            btn_h.addWidget(btn_yes)
            c_layout.addLayout(btn_h)

            main_layout.addWidget(container)


    class TTSPreviewWorkerSignals(QObject):
        done = pyqtSignal(bool)

    class TTSPreviewWorker(QRunnable):
        """Background QRunnable for TTS voice playground preview – never blocks the GUI."""

        def __init__(self, tts_engine, text: str, voice: str, rate: str, pitch: str, volume: str):
            super().__init__()
            self._tts = tts_engine
            self._text = text
            self._voice = voice
            self._rate = rate
            self._pitch = pitch
            self._volume = volume
            self._abort = False
            self.signals = TTSPreviewWorkerSignals()

        def stop_preview(self):
            self._abort = True
            if hasattr(self._tts, "stop"):
                self._tts.stop()

        def run(self):
            if self._abort:
                self.signals.done.emit(False)
                return
            try:
                import os
                from audio_service import _audio_temp_dir, ensure_audio_unmuted
                ensure_audio_unmuted(sink=True, source=False)
                played = False
                wav_path = os.path.join(_audio_temp_dir(), f"friday_test_speech_{os.getpid()}.wav")
                try:
                    if self._tts._synth_wav(self._text, wav_path, self._voice or self._tts.voice, self._rate, self._volume) \
                            and not self._abort:
                        played = bool(self._tts._play_audio_file(wav_path))
                except Exception as e:
                    print(f"[TTS Preview Piper Error]: {e}")
                finally:
                    try:
                        if os.path.exists(wav_path):
                            os.remove(wav_path)
                    except Exception:
                        pass

                if not played and not self._abort:
                    self._tts.speak_sync(
                        self._text,
                        voice_override=self._voice,
                        force=True,
                        allow_summary=False,
                    )
                    played = True
                self.signals.done.emit(played)
            except Exception as e:
                print(f"[TTS Preview Error]: {e}")
                self.signals.done.emit(False)


    def _parse_signed(value, default: int = 0) -> int:
        """'+15%' / '-10Hz' → 15 / -10 (used to restore TTS sliders)."""
        m = re.match(r'\s*([+-]?\d+)', str(value or ""))
        return int(m.group(1)) if m else default

    SETTINGS_QSS = """
/* Same frosted-glass language as MAIN_WINDOW_QSS: white text, translucent white rims, logo blue #29ABE2 */
QDialog#SettingsDialog { background: transparent; }
QDialog#SettingsDialog QFrame#mainContainer { background: transparent; border: none; }
QDialog#SettingsDialog QLabel { background: transparent; }

QDialog#SettingsDialog QFrame#titleBar {
    background: transparent;
    border: none;
    border-bottom: 1px solid rgba(255, 255, 255, 0.14);
    min-height: 52px;
    max-height: 52px;
}
QDialog#SettingsDialog QLabel#titleLabel {
    color: #F8FAFC; font-size: 15px; font-weight: 300; letter-spacing: 4px;
}
QDialog#SettingsDialog QPushButton#closeDialogBtn {
    background-color: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 9px;
    color: #F1F5F9;
    font-size: 14px;
    font-weight: 500;
    min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px;
}
QDialog#SettingsDialog QPushButton#closeDialogBtn:hover {
    background-color: rgba(239, 68, 68, 0.85); border-color: #EF4444; color: #FFFFFF;
}

/* Sidebar navigation */
QDialog#SettingsDialog QFrame#sidebarFrame {
    background: transparent;
    border: none;
    border-right: 1px solid rgba(255, 255, 255, 0.14);
}
QDialog#SettingsDialog QListWidget#sidebarNav {
    background: transparent; border: none; outline: 0; padding: 14px 12px;
}
QDialog#SettingsDialog QListWidget#sidebarNav::item {
    color: #E2E8F0;
    background-color: rgba(255, 255, 255, 0.07);
    border: 1px solid rgba(255, 255, 255, 0.18);
    font-size: 13px;
    font-weight: 500;
    padding: 10px 12px;
    border-radius: 9px;
    margin-bottom: 8px;
}
QDialog#SettingsDialog QListWidget#sidebarNav::item:hover {
    background-color: rgba(255, 255, 255, 0.16); border-color: rgba(255, 255, 255, 0.5); color: #FFFFFF;
}
QDialog#SettingsDialog QListWidget#sidebarNav::item:selected {
    background-color: rgba(41, 171, 226, 0.50); border: 1px solid #7DD3FC; color: #FFFFFF; font-weight: 600;
}

/* Cards (GlassFrame paints the frosted glass itself) */
QDialog#SettingsDialog QFrame#settingsCard { background: transparent; border: none; }
QDialog#SettingsDialog QLabel#cardTitle {
    font-size: 14px; font-weight: 600; color: #F8FAFC; letter-spacing: 0.5px; margin-bottom: 2px;
}
QDialog#SettingsDialog QLabel#cardDesc { font-size: 12px; color: #CBD5E1; }

/* Inputs & combos — like the chat input */
QDialog#SettingsDialog QComboBox,
QDialog#SettingsDialog QFontComboBox,
QDialog#SettingsDialog QLineEdit,
QDialog#SettingsDialog QSpinBox {
    background-color: rgba(8, 16, 30, 0.45);
    border: 1px solid rgba(255, 255, 255, 0.26);
    border-radius: 10px;
    padding: 6px 12px;
    color: #FFFFFF;
    font-size: 13px;
    min-height: 22px;
    selection-background-color: #29ABE2;
}
QDialog#SettingsDialog QLineEdit:hover, QDialog#SettingsDialog QComboBox:hover,
QDialog#SettingsDialog QFontComboBox:hover, QDialog#SettingsDialog QSpinBox:hover {
    border-color: rgba(255, 255, 255, 0.45);
}
QDialog#SettingsDialog QComboBox:focus,
QDialog#SettingsDialog QFontComboBox:focus,
QDialog#SettingsDialog QLineEdit:focus,
QDialog#SettingsDialog QSpinBox:focus {
    border-color: rgba(125, 211, 252, 0.9);
}
QDialog#SettingsDialog QComboBox::drop-down,
QDialog#SettingsDialog QFontComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 30px;
    border: none;
    border-left: 1px solid rgba(255, 255, 255, 0.18);
    background: transparent;
}
QDialog#SettingsDialog QComboBox::down-arrow,
QDialog#SettingsDialog QFontComboBox::down-arrow {
    image: url(@ARROW@); width: 12px; height: 12px;
}
QDialog#SettingsDialog QComboBox QAbstractItemView,
QDialog#SettingsDialog QFontComboBox QAbstractItemView {
    background-color: #0E182A;
    color: #F1F5F9;
    selection-background-color: rgba(41, 171, 226, 0.55);
    selection-color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.25);
    border-radius: 10px;
    padding: 6px;
    outline: 0;
}

/* Scrollbars — like the chat */
QDialog#SettingsDialog QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; border: none; }
QDialog#SettingsDialog QScrollBar::handle:vertical { background: rgba(255, 255, 255, 0.28); border-radius: 3px; min-height: 30px; }
QDialog#SettingsDialog QScrollBar::handle:vertical:hover { background: rgba(255, 255, 255, 0.55); }
QDialog#SettingsDialog QScrollBar::add-line:vertical, QDialog#SettingsDialog QScrollBar::sub-line:vertical,
QDialog#SettingsDialog QScrollBar::add-page:vertical, QDialog#SettingsDialog QScrollBar::sub-page:vertical {
    height: 0px; background: none;
}
QDialog#SettingsDialog QScrollBar:horizontal { height: 0px; }

QDialog#SettingsDialog QStackedWidget,
QDialog#SettingsDialog QScrollArea,
QDialog#SettingsDialog QWidget#qt_scrollarea_viewport,
QDialog#SettingsDialog QWidget#settingsPage {
    background: transparent;
    border: none;
}

/* Buttons — primary = "Wyślij", secondary = ghost buttons of the main window */
QDialog#SettingsDialog QPushButton#btnPrimary,
QDialog#SettingsDialog QPushButton.primaryBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1E63B6, stop:1 #29ABE2);
    border: 1px solid rgba(255, 255, 255, 0.35);
    border-radius: 10px;
    color: #FFFFFF;
    font-weight: 700;
    font-size: 13px;
    padding: 6px 18px;
    min-height: 32px;
}
QDialog#SettingsDialog QPushButton#btnPrimary:hover,
QDialog#SettingsDialog QPushButton.primaryBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2575D0, stop:1 #47BCF0);
}
QDialog#SettingsDialog QPushButton#btnPrimary:disabled,
QDialog#SettingsDialog QPushButton.primaryBtn:disabled {
    background-color: rgba(255, 255, 255, 0.10); color: #94A3B8; border-color: rgba(255, 255, 255, 0.15);
}
QDialog#SettingsDialog QPushButton#btnSecondary,
QDialog#SettingsDialog QPushButton.secondaryBtn,
QDialog#SettingsDialog QPushButton.iconBtn {
    background-color: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.24);
    border-radius: 9px;
    color: #E2E8F0;
    font-weight: 500;
    font-size: 12px;
    padding: 6px 14px;
    min-height: 32px;
}
QDialog#SettingsDialog QPushButton#btnSecondary:hover,
QDialog#SettingsDialog QPushButton.secondaryBtn:hover,
QDialog#SettingsDialog QPushButton.iconBtn:hover {
    background-color: rgba(41, 171, 226, 0.55); border-color: #7DD3FC; color: #FFFFFF;
}

/* Sliders */
QDialog#SettingsDialog QSlider::groove:horizontal {
    height: 6px; background: rgba(255, 255, 255, 0.14); border-radius: 3px; border: none;
}
QDialog#SettingsDialog QSlider::sub-page:horizontal { background: #29ABE2; border-radius: 3px; }
QDialog#SettingsDialog QSlider::handle:horizontal {
    background: #FFFFFF; border: 2px solid #29ABE2; width: 14px; height: 14px; margin: -5px 0; border-radius: 8px;
}

QDialog#SettingsDialog QProgressBar {
    background-color: rgba(255, 255, 255, 0.14); border: none; border-radius: 6px;
    color: #FFFFFF; text-align: center; min-height: 18px;
}
QDialog#SettingsDialog QProgressBar::chunk { background-color: #29ABE2; border-radius: 6px; }

QDialog#SettingsDialog QCheckBox { color: #E2E8F0; font-size: 12px; spacing: 8px; background: transparent; }
QDialog#SettingsDialog QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid rgba(255, 255, 255, 0.35); background-color: rgba(8, 16, 30, 0.45);
}
QDialog#SettingsDialog QCheckBox::indicator:hover { border-color: rgba(125, 211, 252, 0.9); }
QDialog#SettingsDialog QCheckBox::indicator:checked { background-color: #29ABE2; border-color: #7DD3FC; }
QDialog#SettingsDialog QPlainTextEdit#factsEdit {
    background-color: rgba(8, 16, 30, 0.45); border: 1px solid rgba(255, 255, 255, 0.22); border-radius: 10px;
    color: #F1F5F9; font-size: 12px; padding: 6px; selection-background-color: #29ABE2;
}
QDialog#SettingsDialog QListWidget#windowList {
    background-color: rgba(8, 16, 30, 0.45); border: 1px solid rgba(255, 255, 255, 0.22); border-radius: 10px;
    color: #F1F5F9; font-size: 12px; padding: 4px; outline: 0;
}
QDialog#SettingsDialog QListWidget#windowList::item { padding: 6px 8px; border-radius: 6px; }
QDialog#SettingsDialog QListWidget#windowList::item:selected { background-color: rgba(41, 171, 226, 0.50); color: #FFFFFF; }

QDialog#SettingsDialog QFrame#footerBar {
    background: transparent;
    border: none;
    border-top: 1px solid rgba(255, 255, 255, 0.14);
}
"""

    class SettingsDialog(QDialog):
        """Glassmorphism Settings Modal with vertical sidebar navigation and high visual contrast."""
        windows_result = pyqtSignal(object)
        def __init__(self, main_window, orchestrator):
            super().__init__(main_window)
            self.main_window = main_window
            self.orchestrator = orchestrator
            self.config = orchestrator.config
            self.pull_worker = None
            self._preview_worker = None
            self.resize_helper = FramelessResizeHelper(self)
            self.drag_handler = WindowDragHandler(self)

            self.setObjectName("SettingsDialog")
            self.setWindowTitle("F.R.I.D.A.Y. Ustawienia")
            self.setMinimumWidth(780)
            self.setMinimumHeight(560)
            self.resize(840, 640)
            self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            arrow = (Path(__file__).parent / "resources" / "chevron-down.svg").as_posix()
            self.setStyleSheet(SETTINGS_QSS.replace("@ARROW@", arrow))

            self.init_ui()

        def init_ui(self):
            main_dialog_layout = QVBoxLayout(self)
            main_dialog_layout.setContentsMargins(6, 6, 6, 6)

            ui_cfg = getattr(self.config, "ui", None)
            bg = background_image_path(self.config)
            dim = min(0.85, float(getattr(ui_cfg, "background_dim", 0.62) or 0.62) + 0.08)   # denser text than the main window
            self.container = BackdropFrame(bg, dim=dim, mark_path=DEFAULT_MARK if bg == DEFAULT_BACKGROUND else None)
            self.container.setObjectName("mainContainer")
            container_layout = QVBoxLayout(self.container)
            container_layout.setContentsMargins(0, 0, 0, 0)
            container_layout.setSpacing(0)

            # Title Bar
            self.title_bar = DraggableTitleBar()
            self.title_bar.setObjectName("titleBar")
            title_layout = QHBoxLayout(self.title_bar)
            title_layout.setContentsMargins(20, 10, 20, 10)

            header_lbl = QLabel("USTAWIENIA  ·  F.R.I.D.A.Y.")
            header_lbl.setObjectName("titleLabel")

            close_btn = QPushButton("X")
            close_btn.setObjectName("closeDialogBtn")
            close_btn.clicked.connect(self.close)

            title_layout.addWidget(header_lbl)
            title_layout.addStretch()
            title_layout.addWidget(close_btn)

            container_layout.addWidget(self.title_bar)

            # Middle Body (Left Sidebar + Right Content Stack)
            body_frame = QFrame()
            body_layout = QHBoxLayout(body_frame)
            body_layout.setContentsMargins(0, 0, 0, 0)
            body_layout.setSpacing(0)

            # Sidebar
            sidebar = QFrame()
            sidebar.setObjectName("sidebarFrame")
            sidebar.setFixedWidth(220)
            sidebar_layout = QVBoxLayout(sidebar)
            sidebar_layout.setContentsMargins(0, 0, 0, 0)

            self.nav_list = QListWidget()
            self.nav_list.setObjectName("sidebarNav")
            self.nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.nav_list.addItem(QListWidgetItem("🧠  Model AI"))
            self.nav_list.addItem(QListWidgetItem("🔊  Głos & Audio"))
            self.nav_list.addItem(QListWidgetItem("🛡️  Bezpieczeństwo"))
            self.nav_list.addItem(QListWidgetItem("🎨  Wygląd i briefing"))
            self.nav_list.addItem(QListWidgetItem("🖼️  Tapeta"))
            self.nav_list.addItem(QListWidgetItem("🪟  Okna systemu"))
            self.nav_list.addItem(QListWidgetItem("🧠  Pamięć rozmów"))
            self.nav_list.setCurrentRow(0)

            sidebar_layout.addWidget(self.nav_list)
            body_layout.addWidget(sidebar)

            # Right Content Stack
            self.stack = QStackedWidget()
            self.nav_list.currentRowChanged.connect(self.stack.setCurrentIndex)

            # PAGE 0: OLLAMA MODEL
            page_model = QWidget()
            p0_scroll = QScrollArea()
            p0_scroll.setWidgetResizable(True)
            p0_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            p0_content = QWidget()
            p0_content.setObjectName("settingsPage")
            p0_layout = QVBoxLayout(p0_content)
            p0_layout.setContentsMargins(20, 20, 20, 20)
            p0_layout.setSpacing(14)

            # Card 1: Active Model
            c_model = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            c_model.setObjectName("settingsCard")
            cm_layout = QVBoxLayout(c_model)
            cm_layout.setContentsMargins(16, 16, 16, 16)
            cm_layout.setSpacing(10)

            lbl_m_head = QLabel("🧠 Aktywny Model Ollama AI")
            lbl_m_head.setObjectName("cardTitle")
            cm_layout.addWidget(lbl_m_head)

            lbl_select = QLabel("Wybierz model roboczy spośród pobranych w lokalnej instancji Ollama:")
            lbl_select.setObjectName("cardDesc")
            lbl_select.setWordWrap(True)
            cm_layout.addWidget(lbl_select)

            combo_row = QHBoxLayout()
            self.combo_models = QComboBox()
            self.combo_models.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

            self.btn_refresh = QPushButton("🔄 Odśwież")
            self.btn_refresh.setProperty("class", "iconBtn")
            self.btn_refresh.clicked.connect(self.refresh_models)

            combo_row.addWidget(self.combo_models, stretch=1)
            combo_row.addWidget(self.btn_refresh)
            cm_layout.addLayout(combo_row)
            p0_layout.addWidget(c_model)


            p0_layout.addStretch()

            p0_scroll.setWidget(p0_content)
            p0_main_lay = QVBoxLayout(page_model)
            p0_main_lay.setContentsMargins(0, 0, 0, 0)
            p0_main_lay.addWidget(p0_scroll)
            self.stack.addWidget(page_model)

            # PAGE 1: AUDIO & TTS
            page_tts = QWidget()
            p1_scroll = QScrollArea()
            p1_scroll.setWidgetResizable(True)
            p1_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            p1_content = QWidget()
            p1_content.setObjectName("settingsPage")
            p1_layout = QVBoxLayout(p1_content)
            p1_layout.setContentsMargins(20, 20, 20, 20)
            p1_layout.setSpacing(14)

            # Card 1: Voice & Switch
            c_voice = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            c_voice.setObjectName("settingsCard")
            cv_layout = QVBoxLayout(c_voice)
            cv_layout.setContentsMargins(16, 16, 16, 16)
            cv_layout.setSpacing(12)

            lbl_v_head = QLabel("🔊 Konfiguracja Głosu TTS")
            lbl_v_head.setObjectName("cardTitle")
            cv_layout.addWidget(lbl_v_head)

            tts_sw_row = QHBoxLayout()
            tts_info = QVBoxLayout()
            lbl_sw_title = QLabel("Czytanie odpowiedzi na głos")
            lbl_sw_title.setStyleSheet("font-size: 13px; color: #F8FAFC; font-weight: 600;")
            lbl_sw = QLabel("Włącz automatyczną syntezę mowy dla generowanych odpowiedzi asystenta.")
            lbl_sw.setObjectName("cardDesc")
            lbl_sw.setWordWrap(True)
            tts_info.addWidget(lbl_sw_title)
            tts_info.addWidget(lbl_sw)

            self.toggle_tts = QToggleSwitch(checked=getattr(self.config.audio, "tts_enabled", True))
            tts_sw_row.addLayout(tts_info, stretch=1)
            tts_sw_row.addWidget(self.toggle_tts, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cv_layout.addLayout(tts_sw_row)

            v_row = QHBoxLayout()
            lbl_v_sel = QLabel("Wybrany lektor:")
            lbl_v_sel.setStyleSheet("font-size: 12px; color: #CBD5E1; font-weight: 600;")
            self.combo_tts = QComboBox()
            from audio_service import piper_voices, DEFAULT_VOICE
            # local Piper voices (~/.local/share/friday-assistant/piper) — speech is synthesised on this computer
            voices = [(label + " — lokalny", name) for name, label in piper_voices()] or [("Gosia (pl_PL) — brak pliku głosu", DEFAULT_VOICE)]
            current_v = getattr(self.config.audio, "piper_voice", "") or DEFAULT_VOICE
            for label, val in voices:
                self.combo_tts.addItem(label, val)
                if val == current_v:
                    self.combo_tts.setCurrentIndex(self.combo_tts.count() - 1)
            self.combo_tts.currentIndexChanged.connect(self._on_voice_combo_changed)
            v_row.addWidget(lbl_v_sel)
            v_row.addWidget(self.combo_tts, stretch=1)
            cv_layout.addLayout(v_row)
            p1_layout.addWidget(c_voice)

            # Card 2: Voice Playground
            c_test = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            c_test.setObjectName("settingsCard")
            ct_layout = QVBoxLayout(c_test)
            ct_layout.setContentsMargins(16, 16, 16, 16)
            ct_layout.setSpacing(10)

            lbl_t_head = QLabel("🎙️ Testowanie Głosu na Żywo")
            lbl_t_head.setObjectName("cardTitle")
            ct_layout.addWidget(lbl_t_head)

            lbl_test_desc = QLabel("Wpisz tekst próbki i posłuchaj wybranego lektora:")
            lbl_test_desc.setObjectName("cardDesc")
            lbl_test_desc.setWordWrap(True)
            ct_layout.addWidget(lbl_test_desc)

            play_row = QHBoxLayout()
            self.playground_input = QLineEdit("Dzień dobry bossie. Gotowa do pracy.")
            self.btn_preview = QPushButton("▶ Próbka")
            self.btn_preview.setProperty("class", "iconBtn")
            self.btn_preview.clicked.connect(self._on_preview_clicked)

            self.btn_stop_preview = QPushButton("⏹ Stop")
            self.btn_stop_preview.setProperty("class", "iconBtn")
            self.btn_stop_preview.setEnabled(False)
            self.btn_stop_preview.clicked.connect(self._on_stop_preview_clicked)

            play_row.addWidget(self.playground_input, stretch=1)
            play_row.addWidget(self.btn_preview)
            play_row.addWidget(self.btn_stop_preview)
            ct_layout.addLayout(play_row)

            self.lbl_preview_status = QLabel("")
            self.lbl_preview_status.setStyleSheet("font-size: 11px; color: #7DD3FC;")
            ct_layout.addWidget(self.lbl_preview_status)
            p1_layout.addWidget(c_test)

            # Card 3: Advanced Audio Parameters
            c_adv = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            c_adv.setObjectName("settingsCard")
            ca_layout = QVBoxLayout(c_adv)
            ca_layout.setContentsMargins(16, 16, 16, 16)
            ca_layout.setSpacing(10)

            lbl_a_head = QLabel("🎛️ Modulacja Głosu")
            lbl_a_head.setObjectName("cardTitle")
            ca_layout.addWidget(lbl_a_head)

            adv_grid = QGridLayout()
            adv_grid.setVerticalSpacing(10)

            lbl_r = QLabel("Prędkość:")
            lbl_r.setStyleSheet("font-size: 12px; color: #CBD5E1;")
            self.slider_rate = QSlider(Qt.Orientation.Horizontal)
            self.slider_rate.setRange(-50, 50)
            self.slider_rate.setValue(0)
            self.lbl_rate_val = QLabel("+0%")
            self.lbl_rate_val.setStyleSheet("font-size: 11px; color: #7DD3FC; font-weight: bold; min-width: 40px;")
            self.slider_rate.valueChanged.connect(self._on_rate_slider_changed)
            self.slider_rate.setValue(_parse_signed(getattr(self.config.audio, "tts_rate", "+0%")))
            adv_grid.addWidget(lbl_r, 0, 0)
            adv_grid.addWidget(self.slider_rate, 0, 1)
            adv_grid.addWidget(self.lbl_rate_val, 0, 2)

            lbl_p = QLabel("Tonacja (niedostępna w lokalnym głosie):")
            lbl_p.setStyleSheet("font-size: 12px; color: #CBD5E1;")
            self.slider_pitch = QSlider(Qt.Orientation.Horizontal)
            self.slider_pitch.setRange(-50, 50)
            self.slider_pitch.setValue(0)
            self.lbl_pitch_val = QLabel("+0Hz")
            self.lbl_pitch_val.setStyleSheet("font-size: 11px; color: #7DD3FC; font-weight: bold; min-width: 40px;")
            self.slider_pitch.valueChanged.connect(self._on_pitch_slider_changed)
            self.slider_pitch.setValue(_parse_signed(getattr(self.config.audio, "tts_pitch", "+0Hz")))
            self.slider_pitch.setEnabled(False)          # Piper has no pitch control
            adv_grid.addWidget(lbl_p, 1, 0)
            adv_grid.addWidget(self.slider_pitch, 1, 1)
            adv_grid.addWidget(self.lbl_pitch_val, 1, 2)

            lbl_v = QLabel("Głośność:")
            lbl_v.setStyleSheet("font-size: 12px; color: #CBD5E1;")
            self.slider_vol = QSlider(Qt.Orientation.Horizontal)
            self.slider_vol.setRange(-50, 50)
            self.slider_vol.setValue(0)
            self.lbl_vol_val = QLabel("+0%")
            self.lbl_vol_val.setStyleSheet("font-size: 11px; color: #7DD3FC; font-weight: bold; min-width: 40px;")
            self.slider_vol.valueChanged.connect(self._on_vol_slider_changed)
            self.slider_vol.setValue(_parse_signed(getattr(self.config.audio, "tts_volume", "+0%")))
            adv_grid.addWidget(lbl_v, 2, 0)
            adv_grid.addWidget(self.slider_vol, 2, 1)
            adv_grid.addWidget(self.lbl_vol_val, 2, 2)

            ca_layout.addLayout(adv_grid)
            p1_layout.addWidget(c_adv)
            p1_layout.addStretch()

            p1_scroll.setWidget(p1_content)
            p1_main_lay = QVBoxLayout(page_tts)
            p1_main_lay.setContentsMargins(0, 0, 0, 0)
            p1_main_lay.addWidget(p1_scroll)
            self.stack.addWidget(page_tts)

            # PAGE 2: SAFETY & SYSTEM
            page_sys = QWidget()
            p2_scroll = QScrollArea()
            p2_scroll.setWidgetResizable(True)
            p2_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            p2_content = QWidget()
            p2_content.setObjectName("settingsPage")
            p2_layout = QVBoxLayout(p2_content)
            p2_layout.setContentsMargins(20, 20, 20, 20)
            p2_layout.setSpacing(14)

            # Card 1: Safety
            c_safe = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            c_safe.setObjectName("settingsCard")
            cs_layout = QHBoxLayout(c_safe)
            cs_layout.setContentsMargins(16, 16, 16, 16)
            cs_layout.setSpacing(16)

            c1_info = QVBoxLayout()
            c1_info.setSpacing(4)

            lbl_s_head = QLabel("🛡️ Potwierdzenia Shell Executora")
            lbl_s_head.setObjectName("cardTitle")

            lbl_s_desc = QLabel("Wymagaj potwierdzenia użytkownika w interfejsie przed wykonaniem poleceń systemowych w terminalu Linux:")
            lbl_s_desc.setObjectName("cardDesc")
            lbl_s_desc.setWordWrap(True)

            c1_info.addWidget(lbl_s_head)
            c1_info.addWidget(lbl_s_desc)

            self.toggle_safety = QToggleSwitch(checked=getattr(self.config.executor, "require_confirmation", True))

            cs_layout.addLayout(c1_info, stretch=1)
            cs_layout.addWidget(self.toggle_safety, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            p2_layout.addWidget(c_safe)

            # Card 2: Autostart
            c_auto = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            c_auto.setObjectName("settingsCard")
            ca_layout = QHBoxLayout(c_auto)
            ca_layout.setContentsMargins(16, 16, 16, 16)
            ca_layout.setSpacing(16)

            c2_info = QVBoxLayout()
            c2_info.setSpacing(4)

            lbl_a2_head = QLabel("🚀 Systemowy Autostart Linux")
            lbl_a2_head.setObjectName("cardTitle")

            lbl_a_desc = QLabel("Uruchamiaj F.R.I.D.A.Y. automatycznie podczas logowania do środowiska graficznego Linux:")
            lbl_a_desc.setObjectName("cardDesc")
            lbl_a_desc.setWordWrap(True)

            c2_info.addWidget(lbl_a2_head)
            c2_info.addWidget(lbl_a_desc)

            try:
                import service_manager as _sm
                autostart_on = _sm.is_on()
            except Exception:
                autostart_on = Path("~/.config/autostart/friday-assistant.desktop").expanduser().exists()
            self.toggle_autostart = QToggleSwitch(checked=autostart_on)

            ca_layout.addLayout(c2_info, stretch=1)
            ca_layout.addWidget(self.toggle_autostart, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            p2_layout.addWidget(c_auto)
            p2_layout.addStretch()

            p2_scroll.setWidget(p2_content)
            p2_main_lay = QVBoxLayout(page_sys)
            p2_main_lay.setContentsMargins(0, 0, 0, 0)
            p2_main_lay.addWidget(p2_scroll)
            self.stack.addWidget(page_sys)

            # PAGE 3: TYPOGRAPHY & UI
            page_ui = QWidget()
            p3_scroll = QScrollArea()
            p3_scroll.setWidgetResizable(True)
            p3_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            p3_content = QWidget()
            p3_content.setObjectName("settingsPage")
            p3_layout = QVBoxLayout(p3_content)
            p3_layout.setContentsMargins(20, 20, 20, 20)
            p3_layout.setSpacing(14)

            c_typo = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            c_typo.setObjectName("settingsCard")
            cty_layout = QVBoxLayout(c_typo)
            cty_layout.setContentsMargins(16, 16, 16, 16)
            cty_layout.setSpacing(12)

            lbl_u_head = QLabel("🎨 Czcionka i Skala Interfejsu")
            lbl_u_head.setObjectName("cardTitle")
            cty_layout.addWidget(lbl_u_head)

            lbl_u_desc = QLabel("Dostosuj krój oraz skalę tekstu w całym oknie F.R.I.D.A.Y.:")
            lbl_u_desc.setObjectName("cardDesc")
            lbl_u_desc.setWordWrap(True)
            cty_layout.addWidget(lbl_u_desc)

            font_row = QHBoxLayout()
            lbl_font = QLabel("Krój czcionki:")
            lbl_font.setStyleSheet("font-size: 12px; color: #CBD5E1; font-weight: 600;")
            app_font = QApplication.instance().font() if QApplication.instance() else QFont()
            self._initial_font = QFont(app_font)
            self.font_combo = QFontComboBox()
            self.font_combo.setCurrentFont(QFont(getattr(self.config.ui, "font_family", "") or app_font.family()))
            self.font_combo.currentFontChanged.connect(self._on_font_family_changed)
            font_row.addWidget(lbl_font)
            font_row.addWidget(self.font_combo, stretch=1)
            cty_layout.addLayout(font_row)

            font_size_row = QHBoxLayout()
            lbl_f_size = QLabel("Rozmiar czcionki:")
            lbl_f_size.setStyleSheet("font-size: 12px; color: #CBD5E1; font-weight: 600;")
            self.font_size_slider = QSlider(Qt.Orientation.Horizontal)
            self.font_size_slider.setRange(9, 16)
            initial_size = int(getattr(self.config.ui, "font_size", 0) or app_font.pointSize() or 11)
            self.font_size_slider.setValue(max(9, min(16, initial_size)))
            self.lbl_font_size_val = QLabel(f"{self.font_size_slider.value()} pt")
            self.lbl_font_size_val.setStyleSheet("font-size: 12px; color: #7DD3FC; font-weight: bold; min-width: 40px;")
            self.font_size_slider.valueChanged.connect(self._on_font_size_changed)
            font_size_row.addWidget(lbl_f_size)
            font_size_row.addWidget(self.font_size_slider, stretch=1)
            font_size_row.addWidget(self.lbl_font_size_val)
            cty_layout.addLayout(font_size_row)
            p3_layout.addWidget(c_typo)

            c_brief = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            c_brief.setObjectName("settingsCard")
            cb_layout = QVBoxLayout(c_brief)
            cb_layout.setContentsMargins(16, 16, 16, 16)
            cb_layout.setSpacing(10)
            lbl_b_head = QLabel("🌅 Briefing powitalny")
            lbl_b_head.setObjectName("cardTitle")
            lbl_b_desc = QLabel("Po uruchomieniu F.R.I.D.A.Y. wita się i sprawdza stan systemu — wszystko lokalnie, bez internetu.")
            lbl_b_desc.setObjectName("cardDesc")
            lbl_b_desc.setWordWrap(True)
            cb_layout.addWidget(lbl_b_head)
            cb_layout.addWidget(lbl_b_desc)

            self.input_user_name = QLineEdit(getattr(self.config.ui, "user_name", "") or "")
            self.input_user_name.setPlaceholderText("Jak mam się do Ciebie zwracać? (opcjonalnie)")
            cb_layout.addWidget(self.input_user_name)

            for attr, label, key in (("toggle_briefing", "Briefing przy starcie", "startup_briefing"),
                                     ("toggle_briefing_speak", "Czytaj briefing na głos (nawet przy wyłączonym czytaniu odpowiedzi)", "briefing_speak")):
                row = QHBoxLayout()
                lbl = QLabel(label)
                lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; font-weight: 600;")
                lbl.setWordWrap(True)
                toggle = QToggleSwitch(checked=bool(getattr(self.config.ui, key, True)))
                setattr(self, attr, toggle)
                row.addWidget(lbl, stretch=1)
                row.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                cb_layout.addLayout(row)
            p3_layout.addWidget(c_brief)
            p3_layout.addStretch()

            p3_scroll.setWidget(p3_content)
            p3_main_lay = QVBoxLayout(page_ui)
            p3_main_lay.setContentsMargins(0, 0, 0, 0)
            p3_main_lay.addWidget(p3_scroll)
            self.stack.addWidget(page_ui)

            # PAGE 3b: WALLPAPER
            self._build_wallpaper_page()

            self._build_windows_page()
            self._build_memory_page()

            body_layout.addWidget(self.stack, stretch=1)
            container_layout.addWidget(body_frame, stretch=1)

            # Footer
            footer_bar = QFrame()
            footer_bar.setObjectName("footerBar")
            footer_layout = QHBoxLayout(footer_bar)
            footer_layout.setContentsMargins(20, 12, 20, 14)
            footer_layout.addStretch()

            btn_cancel = QPushButton("Anuluj")
            btn_cancel.setProperty("class", "secondaryBtn")
            btn_cancel.setFixedSize(110, 38)
            btn_cancel.clicked.connect(self.reject)
            close_btn.clicked.disconnect()
            close_btn.clicked.connect(self.reject)

            btn_save = QPushButton("💾 Zapisz Ustawienia")
            btn_save.setProperty("class", "primaryBtn")
            btn_save.setFixedSize(195, 38)
            btn_save.clicked.connect(self.save_settings)

            footer_layout.addWidget(btn_cancel)
            footer_layout.addWidget(btn_save)

            container_layout.addWidget(footer_bar)
            main_dialog_layout.addWidget(self.container)

            # Load models list on init
            self.refresh_models()

        def mousePressEvent(self, event):
            if not self.resize_helper.handle_mouse_press(event):
                super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            if not self.resize_helper.handle_mouse_move(event):
                super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            if not self.resize_helper.handle_mouse_release(event):
                super().mouseReleaseEvent(event)

        def _on_rate_slider_changed(self, val: int):
            txt = f"+{val}%" if val >= 0 else f"{val}%"
            self.lbl_rate_val.setText(txt)

        def _on_pitch_slider_changed(self, val: int):
            txt = f"+{val}Hz" if val >= 0 else f"{val}Hz"
            self.lbl_pitch_val.setText(txt)

        def _on_vol_slider_changed(self, val: int):
            txt = f"+{val}%" if val >= 0 else f"{val}%"
            self.lbl_vol_val.setText(txt)


        @staticmethod
        def _set_status(label: QLabel, message: str, ok):
            color = "#34D399" if ok else ("#F87171" if ok is False and "❌" in message else "#CBD5E1")
            label.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {color};")
            label.setText(message)

        # ── page helpers ─────────────────────────────────────────────────
        def _scroll_page(self):
            page = QWidget()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            content = QWidget()
            content.setObjectName("settingsPage")
            lay = QVBoxLayout(content)
            lay.setContentsMargins(20, 20, 20, 20)
            lay.setSpacing(14)
            scroll.setWidget(content)
            outer = QVBoxLayout(page)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(scroll)
            return page, lay

        @staticmethod
        def _card(title: str, desc: str = ""):
            card = GlassFrame(radius=14.0, tint=(255, 255, 255, 22))
            card.setObjectName("settingsCard")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(16, 16, 16, 16)
            lay.setSpacing(10)
            head = QLabel(title)
            head.setObjectName("cardTitle")
            lay.addWidget(head)
            if desc:
                d = QLabel(desc)
                d.setObjectName("cardDesc")
                d.setWordWrap(True)
                lay.addWidget(d)
            return card, lay

        @staticmethod
        def _row_label(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; font-weight: 600;")
            return lbl

        # ── Wallpaper page: gallery, live preview, own image, dimming ──
        def _build_wallpaper_page(self):
            ui_cfg = getattr(self.config, "ui", None)
            self._wp_initial = (str(getattr(ui_cfg, "background_image", "") or ""),
                                float(getattr(ui_cfg, "background_dim", 0.62) or 0.62))
            self._wp_selected = self._wp_initial[0]
            self._wp_items: list = []
            page, lay = self._scroll_page()
            card, cl = self._card("🖼️ Tapeta", "Kliknij miniaturę — tło zmienia się od razu. „Zapisz Ustawienia” "
                                              "zachowa wybór, „Anuluj” przywróci poprzednią tapetę.")
            frow = QHBoxLayout()
            frow.addWidget(self._row_label("Pokaż:"))
            self.combo_wp_group = QComboBox()
            self.combo_wp_group.addItems(["Wszystkie", "Wbudowane", "Twoje", "Systemowe", "Obrazy"])
            self.combo_wp_group.currentTextChanged.connect(lambda _t: self._fill_wallpapers())
            frow.addWidget(self.combo_wp_group)
            frow.addStretch()
            cl.addLayout(frow)
            self.wp_list = QListWidget()
            self.wp_list.setObjectName("wallpaperGrid")
            self.wp_list.setViewMode(QListWidget.ViewMode.IconMode)
            self.wp_list.setIconSize(QSize(176, 99))
            self.wp_list.setGridSize(QSize(194, 138))
            self.wp_list.setResizeMode(QListWidget.ResizeMode.Adjust)
            self.wp_list.setMovement(QListWidget.Movement.Static)
            self.wp_list.setWordWrap(True)
            self.wp_list.setMinimumHeight(300)
            self.wp_list.setUniformItemSizes(True)
            self.wp_list.setStyleSheet(
                "QListWidget#wallpaperGrid { background: rgba(8,16,30,0.35); border: 1px solid rgba(255,255,255,0.12);"
                " border-radius: 10px; padding: 6px; }"
                "QListWidget#wallpaperGrid::item { color: #E2E8F0; border-radius: 8px; padding: 4px; }"
                "QListWidget#wallpaperGrid::item:selected { background: rgba(41,171,226,0.45);"
                " border: 1px solid #29ABE2; }"
                "QListWidget#wallpaperGrid::item:hover { background: rgba(255,255,255,0.08); }")
            self.wp_list.itemClicked.connect(self._on_wallpaper_clicked)
            cl.addWidget(self.wp_list)
            brow = QHBoxLayout()
            for text, slot, attr in (("📁 Dodaj własny obraz…", self._import_wallpaper, "btn_wp_add"),
                                     ("🗑 Usuń z galerii", self._remove_wallpaper, "btn_wp_del"),
                                     ("↺ Logo krzywińskidev.pl", self._default_wallpaper, "btn_wp_default")):
                b = QPushButton(text)
                b.setProperty("class", "secondaryBtn")
                b.clicked.connect(slot)
                setattr(self, attr, b)
                brow.addWidget(b)
            brow.addStretch()
            cl.addLayout(brow)
            drow = QHBoxLayout()
            drow.addWidget(self._row_label("Przyciemnienie tła:"))
            self.slider_wp_dim = QSlider(Qt.Orientation.Horizontal)
            self.slider_wp_dim.setRange(20, 85)
            self.slider_wp_dim.setValue(int(round(self._wp_initial[1] * 100)))
            self.lbl_wp_dim = QLabel(f"{self.slider_wp_dim.value()}%")
            self.lbl_wp_dim.setStyleSheet("font-size: 12px; color: #7DD3FC; font-weight: bold; min-width: 40px;")
            self.slider_wp_dim.valueChanged.connect(self._on_wallpaper_dim)
            drow.addWidget(self.slider_wp_dim, stretch=1)
            drow.addWidget(self.lbl_wp_dim)
            cl.addLayout(drow)
            hint = QLabel("Jaśniejsze zdjęcia wymagają mocniejszego przyciemnienia, żeby tekst był czytelny. "
                          "Dodany obraz kopiuję do ~/.local/share/friday/tapety, więc tło zostanie nawet po "
                          "przeniesieniu oryginału.")
            hint.setObjectName("cardDesc")
            hint.setWordWrap(True)
            cl.addWidget(hint)
            lay.addWidget(card)
            lay.addStretch()
            self.stack.addWidget(page)
            self._wp_page_index = self.stack.count() - 1
            self._wp_loaded = False
            self.stack.currentChanged.connect(lambda i: i == self._wp_page_index and self._ensure_wallpapers())

        def _ensure_wallpapers(self):
            if not self._wp_loaded:
                self._wp_loaded = True
                import wallpapers
                self._wp_items = wallpapers.gallery()
                self._fill_wallpapers()

        @staticmethod
        def _wallpaper_thumb(path: str) -> QIcon:
            from PyQt6.QtGui import QImageReader
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid() and size.width() > 0:
                scale = max(176 / size.width(), 99 / size.height())
                reader.setScaledSize(QSize(max(1, int(size.width() * scale)), max(1, int(size.height() * scale))))
            img = reader.read()
            if img.isNull():
                return QIcon()
            x = max(0, (img.width() - 176) // 2)
            y = max(0, (img.height() - 99) // 2)
            return QIcon(QPixmap.fromImage(img.copy(x, y, 176, 99)))

        def _fill_wallpapers(self):
            if not getattr(self, "_wp_loaded", False):
                return
            import wallpapers
            group = self.combo_wp_group.currentText()
            current = self._wp_selected or str(wallpapers.LOGO)
            self.wp_list.clear()
            for it in self._wp_items:
                if group != "Wszystkie" and it["group"] != group:
                    continue
                icon = self._wallpaper_thumb(it["path"])
                if icon.isNull():
                    continue
                item = QListWidgetItem(icon, it["name"])
                item.setData(Qt.ItemDataRole.UserRole, it["path"])
                item.setToolTip(f"{it['group']} · {it['path']}")
                self.wp_list.addItem(item)
                if Path(it["path"]) == Path(current):
                    item.setSelected(True)
                    self.wp_list.setCurrentItem(item)
            self.btn_wp_del.setEnabled(any(i["group"] == "Twoje" for i in self._wp_items))

        def _preview_wallpaper(self):
            import wallpapers
            path = self._wp_selected or str(wallpapers.LOGO)
            dim = self.slider_wp_dim.value() / 100.0
            if hasattr(self.main_window, "apply_wallpaper"):
                self.main_window.apply_wallpaper(path, dim)
            p = Path(path)
            self.container.set_image(p, min(0.85, dim + 0.08), mark_path=DEFAULT_MARK if p == DEFAULT_BACKGROUND else None)
            for g in self.container.findChildren(GlassFrame):
                g.update()

        def _on_wallpaper_clicked(self, item):
            self._wp_selected = item.data(Qt.ItemDataRole.UserRole)
            self._preview_wallpaper()

        def _on_wallpaper_dim(self, value: int):
            self.lbl_wp_dim.setText(f"{value}%")
            self._preview_wallpaper()

        def _import_wallpaper(self):
            from PyQt6.QtWidgets import QFileDialog
            import wallpapers
            start = str(wallpapers.pictures_dir() or Path.home())
            path, _ = QFileDialog.getOpenFileName(self, "Wybierz obraz na tapetę", start,
                                                  "Obrazy (*.jpg *.jpeg *.png *.webp *.bmp)")
            if not path:
                return
            res = wallpapers.import_image(path)
            if not res.get("ok"):
                GlassMessageBox.show_warning(self, "Tapeta", res.get("error", "Nie udało się dodać obrazu."))
                return
            self._wp_selected = res["path"]
            self._wp_items = wallpapers.gallery()
            self._wp_loaded = True
            self.combo_wp_group.setCurrentText("Wszystkie")
            self._fill_wallpapers()
            self._preview_wallpaper()

        def _remove_wallpaper(self):
            import wallpapers
            item = self.wp_list.currentItem()
            path = item.data(Qt.ItemDataRole.UserRole) if item else ""
            if not path or not wallpapers.remove_user_image(path):
                GlassMessageBox.show_warning(self, "Tapeta", "Usunąć można tylko własne obrazy (grupa „Twoje”).")
                return
            if Path(path) == Path(self._wp_selected or ""):
                self._wp_selected = ""
                self._preview_wallpaper()
            self._wp_items = wallpapers.gallery()
            self._fill_wallpapers()

        def _default_wallpaper(self):
            self._wp_selected = ""
            self.slider_wp_dim.setValue(62)
            self._fill_wallpapers()
            self._preview_wallpaper()

        def _commit_wallpaper(self):
            import wallpapers
            if not hasattr(self, "slider_wp_dim"):
                return
            self.config.ui.background_image = wallpapers.config_value(self._wp_selected) if self._wp_selected else ""
            self.config.ui.background_dim = round(self.slider_wp_dim.value() / 100.0, 2)

        def _revert_wallpaper(self):
            if not hasattr(self, "_wp_initial") or not hasattr(self.main_window, "apply_wallpaper"):
                return
            path, dim = self._wp_initial
            self.main_window.apply_wallpaper(path, dim)

        # ── Memory page ──────────────────────────────────────────────────
        def _build_memory_page(self):
            from PyQt6.QtWidgets import QPlainTextEdit
            mem_cfg = getattr(self.config, "memory", None)
            memory = getattr(self.orchestrator, "memory", None)
            page, lay = self._scroll_page()
            card, cl = self._card("🧠 Pamięć rozmów",
                                  "Każda rozmowa zapisuje się automatycznie (Twoje pytania i moje odpowiedzi — bez treści "
                                  "stron i wyników narzędzi) jako pliki dzienne .md i .jsonl. Po restarcie wracam do "
                                  "ostatniej rozmowy, a na „pamiętasz, o czym rozmawialiśmy…?” przeszukuję archiwum.")
            self.lbl_mem_status = QLabel()
            self.lbl_mem_status.setWordWrap(True)
            cl.addWidget(self.lbl_mem_status)
            prow = QHBoxLayout()
            self.input_mem_dir = QLineEdit(str(getattr(mem_cfg, "dir", "") or ""))
            self.input_mem_dir.setPlaceholderText("Folder pamięci")
            btn_pick = QPushButton("📁 Wybierz…")
            btn_pick.setProperty("class", "secondaryBtn")
            btn_pick.clicked.connect(self._pick_memory_dir)
            btn_open = QPushButton("Otwórz")
            btn_open.setProperty("class", "secondaryBtn")
            btn_open.clicked.connect(self._open_memory_dir)
            prow.addWidget(self.input_mem_dir, stretch=1)
            prow.addWidget(btn_pick)
            prow.addWidget(btn_open)
            cl.addLayout(prow)
            for attr, label, key, default in (
                    ("toggle_mem_save", "Zapisuj rozmowy automatycznie", "autosave", True),
                    ("toggle_mem_restore", "Po uruchomieniu wracaj do ostatniej rozmowy (z ostatnich 12 h)", "restore", True)):
                row = QHBoxLayout()
                row.addWidget(self._row_label(label), stretch=1)
                toggle = QToggleSwitch(checked=bool(getattr(mem_cfg, key, default)))
                setattr(self, attr, toggle)
                row.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                cl.addLayout(row)
            lay.addWidget(card)
            card2, c2 = self._card("📌 Trwałe fakty",
                                  "Rzeczy, które mam zawsze pamiętać — po jednej w linii. Głosowo: „zapamiętaj, że …”, "
                                  "„zapomnij o …”.")
            self.edit_mem_facts = QPlainTextEdit()
            self.edit_mem_facts.setObjectName("factsEdit")
            self.edit_mem_facts.setMinimumHeight(140)
            self.edit_mem_facts.setPlainText("\n".join(memory.facts()) if memory is not None else "")
            c2.addWidget(self.edit_mem_facts)
            lay.addWidget(card2)
            import code_workspace
            card3, c3 = self._card("📁 Folder na wygenerowany kod",
                                   "Tu F.R.I.D.A.Y. zapisuje strony i kod, który tworzy — każda nowa strona w osobnym "
                                   "podfolderze, wyniki /agent w podfolderze „agenci”. fridaycli uruchomiony w katalogu "
                                   "projektu pracuje w tym katalogu.")
            crow = QHBoxLayout()
            self.input_code_dir = QLineEdit(str(code_workspace.code_dir(self.config)))
            self.input_code_dir.setPlaceholderText("Folder na kod")
            b_pick = QPushButton("📁 Wybierz…")
            b_pick.setProperty("class", "secondaryBtn")
            b_pick.clicked.connect(self._pick_code_dir)
            b_open = QPushButton("Otwórz")
            b_open.setProperty("class", "secondaryBtn")
            b_open.clicked.connect(lambda: self._open_dir(self.input_code_dir.text()))
            crow.addWidget(self.input_code_dir, stretch=1)
            crow.addWidget(b_pick)
            crow.addWidget(b_open)
            c3.addLayout(crow)
            lay.addWidget(card3)
            lay.addStretch()
            self.stack.addWidget(page)
            self._refresh_memory_status()

        def _refresh_memory_status(self):
            memory = getattr(self.orchestrator, "memory", None)
            if memory is None:
                return
            days = sorted(memory.talks.glob("*.jsonl"))
            size = sum(p.stat().st_size for p in memory.talks.glob("*")) / 1024
            msg = (f"✅ Zapisuję do: {memory.dir} — dni w archiwum: {len(days)}, {size:.0f} KB"
                   + (f" (od {days[0].stem})" if days else ""))
            if memory.fallback:
                msg = f"⚠️ Wybrany folder jest niedostępny — zapisuję tymczasowo do {memory.dir}"
            self._set_status(self.lbl_mem_status, msg, not memory.fallback)

        def _pick_memory_dir(self):
            from PyQt6.QtWidgets import QFileDialog
            path = QFileDialog.getExistingDirectory(self, "Folder pamięci rozmów", self.input_mem_dir.text() or str(Path.home()))
            if path:
                self.input_mem_dir.setText(path)

        def _pick_code_dir(self):
            from PyQt6.QtWidgets import QFileDialog
            path = QFileDialog.getExistingDirectory(self, "Folder na wygenerowany kod", self.input_code_dir.text() or str(Path.home()))
            if path:
                self.input_code_dir.setText(path)

        @staticmethod
        def _open_dir(path: str):
            from PyQt6.QtGui import QDesktopServices
            from PyQt6.QtCore import QUrl
            if path and Path(path).expanduser().is_dir():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).expanduser())))

        def _commit_code_dir(self):
            import code_workspace
            if not hasattr(self, "input_code_dir"):
                return
            new = self.input_code_dir.text().strip()
            ws = getattr(self.config, "workspace", None)
            if ws is None or not new:
                return
            old = code_workspace.code_dir(self.config)
            ws.code_dir = new
            target = code_workspace.ensure(Path(new).expanduser())
            mgr = getattr(self.orchestrator, "workspace_mgr", None)
            if target is not None and mgr is not None and code_workspace.is_inside(mgr.root_dir, old):
                mgr.set_root_dir(str(target))             # was working in the old code folder → move with it

        def _open_memory_dir(self):
            from PyQt6.QtGui import QDesktopServices
            from PyQt6.QtCore import QUrl
            memory = getattr(self.orchestrator, "memory", None)
            target = str(memory.dir) if memory is not None else self.input_mem_dir.text()
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))

        # ── Windows page ─────────────────────────────────────────────────
        def _build_windows_page(self):
            page, lay = self._scroll_page()
            card, cl = self._card("🪟 Zamykanie okien",
                                  "„Zamknij Firefoxa”, „zamknij to okno”, „zamknij wszystkie okna oprócz terminala”. "
                                  "GNOME na Waylandzie pozwala zamykać cudze okna tylko powłoce, dlatego F.R.I.D.A.Y. "
                                  "używa własnego małego rozszerzenia GNOME. Po instalacji trzeba się raz wylogować "
                                  "i zalogować ponownie. Zamykanie kilku okien zawsze wymaga potwierdzenia.")
            self.lbl_win_status = QLabel()
            self.lbl_win_status.setWordWrap(True)
            cl.addWidget(self.lbl_win_status)
            brow = QHBoxLayout()
            brow.addStretch()
            self.btn_win_install = QPushButton("🧩 Zainstaluj / włącz rozszerzenie")
            self.btn_win_install.setProperty("class", "primaryBtn")
            self.btn_win_install.clicked.connect(self._install_window_extension)
            brow.addWidget(self.btn_win_install)
            cl.addLayout(brow)
            lay.addWidget(card)
            card2, c2 = self._card("📋 Otwarte okna")
            self.list_windows = QListWidget()
            self.list_windows.setObjectName("windowList")
            self.list_windows.setMinimumHeight(170)
            self.list_windows.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
            c2.addWidget(self.list_windows)
            wrow = QHBoxLayout()
            btn_refresh = QPushButton("🔄 Odśwież")
            btn_refresh.setProperty("class", "secondaryBtn")
            btn_refresh.clicked.connect(self._refresh_windows)
            btn_close = QPushButton("✕ Zamknij zaznaczone")
            btn_close.setProperty("class", "secondaryBtn")
            btn_close.clicked.connect(self._close_selected_windows)
            wrow.addWidget(btn_refresh)
            wrow.addStretch()
            wrow.addWidget(btn_close)
            c2.addLayout(wrow)
            lay.addWidget(card2)
            lay.addStretch()
            self.stack.addWidget(page)
            self._win_page_index = self.stack.count() - 1
            self.windows_result.connect(self._on_windows_result)
            self.stack.currentChanged.connect(lambda i: i == self._win_page_index and self._refresh_windows())

        def _window_control(self):
            return getattr(self.orchestrator, "windows", None)

        def _refresh_windows(self):
            wc = self._window_control()
            if wc is None:
                return

            def run():
                try:
                    self.windows_result.emit({"status": wc.extension_status(), "listing": wc.list_windows()})
                except Exception as e:
                    self.windows_result.emit({"error": str(e)})
            threading.Thread(target=run, daemon=True).start()

        def _on_windows_result(self, res):
            if res.get("error"):
                self._set_status(self.lbl_win_status, f"❌ {res['error']}", False)
                return
            if "installed" in res:                   # result of the install button
                self.btn_win_install.setEnabled(True)
                self._set_status(self.lbl_win_status, res["message"], res.get("ok"))
                return
            st = res["status"]
            self._set_status(self.lbl_win_status, st["message"], True if st["active"] else None)
            self.btn_win_install.setVisible(not st["active"])
            from window_control import describe
            self.list_windows.clear()
            for w in res["listing"]["windows"]:
                if w["self"]:
                    continue
                item = QListWidgetItem(describe(w) + ("  🔒" if w["protected"] else ""))
                item.setData(Qt.ItemDataRole.UserRole, w)
                if w["protected"]:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                self.list_windows.addItem(item)

        def _install_window_extension(self):
            wc = self._window_control()
            if wc is None:
                return
            self.btn_win_install.setEnabled(False)

            def run():
                try:
                    out = wc.install_extension()
                except Exception as e:
                    out = {"ok": False, "message": f"❌ {e}"}
                self.windows_result.emit({**out, "installed": True})
            threading.Thread(target=run, daemon=True).start()

        def _close_selected_windows(self):
            wc = self._window_control()
            items = self.list_windows.selectedItems()
            if wc is None or not items:
                return
            chosen = [it.data(Qt.ItemDataRole.UserRole) for it in items]
            source = "friday" if wc.friday_extension_active() else "monitor"
            if source != "friday" or len(chosen) > 1:
                reason = ("Zamknę okna tak jak przycisk ✕." if source == "friday" else
                          "Rozszerzenie nie jest załadowane — zakończę CAŁE aplikacje (SIGTERM), niezapisane zmiany mogą przepaść.")
                names = "\n".join(it.text() for it in items)
                if not self.main_window.request_safety_confirmation(f"Zamknij:\n{names}", reason):
                    return
            res = wc.close(chosen, source)
            self._set_status(self.lbl_win_status, res["message"] or "Nic nie zamknięto.", res["ok"])
            QTimer.singleShot(700, self._refresh_windows)

        def reject(self):
            app = QApplication.instance()
            if app and hasattr(self, "_initial_font"):
                app.setFont(self._initial_font)
            self._revert_wallpaper()
            if self._preview_worker:
                self._preview_worker.stop_preview()
            super().reject()

        def refresh_models(self):
            self.combo_models.clear()
            models = self.orchestrator.llm.list_models()
            current_m = self.config.llm.model
            for m in models:
                self.combo_models.addItem(m)
                if m == current_m:
                    self.combo_models.setCurrentIndex(self.combo_models.count() - 1)
            if not models:
                self.combo_models.addItem(current_m)

        def _on_voice_combo_changed(self, _index: int = 0):
            voice_code = self.combo_tts.currentData()
            if voice_code:
                self.config.audio.piper_voice = voice_code
                self.orchestrator.tts.voice = voice_code
                self.orchestrator.tts.prewarm()          # a cloned voice loads its model now, not on first speech

        def test_voice(self):
            voice_code = self.combo_tts.currentData()
            self.orchestrator.tts.speak_sync("Dzień dobry bossie. Oto próbka mojego głosu.", voice_override=voice_code, force=True)

        # ── Typography live callbacks ──────────────────────────────────────
        def _on_font_family_changed(self, font: QFont):
            size = self.font_size_slider.value()
            app = QApplication.instance()
            if app:
                f = QFont(font.family(), size)
                f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
                app.setFont(f)

        def _on_font_size_changed(self, value: int):
            self.lbl_font_size_val.setText(f"{value} pt")
            family = self.font_combo.currentFont().family()
            app = QApplication.instance()
            if app:
                f = QFont(family, value)
                f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
                app.setFont(f)

        # ── TTS Playground callbacks ───────────────────────────────────────
        def _rate_str(self):
            v = self.slider_rate.value()
            return f"+{v}%" if v >= 0 else f"{v}%"

        def _pitch_str(self):
            v = self.slider_pitch.value()
            return f"+{v}Hz" if v >= 0 else f"{v}Hz"

        def _vol_str(self):
            v = self.slider_vol.value()
            return f"+{v}%" if v >= 0 else f"{v}%"

        def _on_preview_clicked(self):
            text = self.playground_input.text().strip()
            if not text:
                text = "Dzień dobry bossie. Gotowa do pracy."
            voice = self.combo_tts.currentData() or ""
            self.btn_preview.setEnabled(False)
            self.btn_stop_preview.setEnabled(True)
            self.lbl_preview_status.setText("⏳ Generowanie podglądu...")

            self._preview_worker = TTSPreviewWorker(
                self.orchestrator.tts, text, voice,
                self._rate_str(), self._pitch_str(), self._vol_str()
            )
            self._preview_worker.signals.done.connect(self._on_preview_done)
            QThreadPool.globalInstance().start(self._preview_worker)

        def _on_stop_preview_clicked(self):
            if self._preview_worker:
                self._preview_worker.stop_preview()
            self._on_preview_done(False)

        def _on_preview_done(self, success: bool):
            self.btn_preview.setEnabled(True)
            self.btn_stop_preview.setEnabled(False)
            self.lbl_preview_status.setText("✅ Gotowe." if success else "⚠️ Podgląd przerwany lub niedostępny.")

        @staticmethod
        def _write_desktop_autostart(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "[Desktop Entry]\nType=Application\nName=F.R.I.D.A.Y.\n"
                f"Exec={Path.home() / '.local' / 'bin' / 'friday'}\nIcon=friday-assistant\n"
                "Comment=Autonomiczny Asystent Systemowy AI\nTerminal=false\n"
                "Categories=Utility;Development;System;ArtificialIntelligence;\n"
                "StartupWMClass=friday-assistant\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")

        def save_settings(self):
            selected_model = self.combo_models.currentText()
            if selected_model:
                self.config.llm.model = selected_model
                self.orchestrator.llm.model = selected_model

            selected_voice = self.combo_tts.currentData()
            if selected_voice:
                self.config.audio.piper_voice = selected_voice
                self.orchestrator.tts.voice = selected_voice

            tts_val = self.toggle_tts.isChecked()
            self.config.audio.tts_enabled = tts_val
            self.orchestrator.tts.enabled = tts_val
            if hasattr(self.main_window, 'refresh_tts_button'):
                self.main_window.refresh_tts_button()

            safety_val = self.toggle_safety.isChecked()
            self.config.executor.require_confirmation = safety_val
            self.orchestrator.executor.require_confirmation = safety_val
            if hasattr(self.main_window, 'safety_toggle'):
                self.main_window.safety_toggle.blockSignals(True)
                self.main_window.safety_toggle.setChecked(safety_val)
                self.main_window.safety_toggle.blockSignals(False)

            # "Uruchamiaj przy starcie": prefer a systemd user service; fall back to a .desktop entry only
            # where systemd --user is unavailable. The two never run at once (no double launch).
            autostart_path = Path("~/.config/autostart/friday-assistant.desktop").expanduser()
            want_autostart = self.toggle_autostart.isChecked()
            try:
                import service_manager as _sm
                if want_autostart:
                    (_sm.install_and_enable() if _sm.available()
                     else self._write_desktop_autostart(autostart_path))
                else:
                    _sm.turn_off_all()
            except Exception as e:
                print(f"[Autostart Error]: {e}")
                if want_autostart:
                    self._write_desktop_autostart(autostart_path)


            mem_cfg = getattr(self.config, "memory", None)
            memory = getattr(self.orchestrator, "memory", None)
            if mem_cfg is not None and hasattr(self, "input_mem_dir"):
                new_dir = self.input_mem_dir.text().strip() or str(getattr(mem_cfg, "dir", ""))
                changed = new_dir != str(getattr(mem_cfg, "dir", ""))
                mem_cfg.dir = new_dir
                mem_cfg.autosave = self.toggle_mem_save.isChecked()
                mem_cfg.restore = self.toggle_mem_restore.isChecked()
                if memory is not None:
                    facts = [l.strip(" -•\t") for l in self.edit_mem_facts.toPlainText().splitlines() if l.strip(" -•\t")]
                    if changed:
                        from chat_memory import ChatMemory
                        session = memory.session
                        memory = ChatMemory(self.config)
                        memory.session = session
                        self.orchestrator.memory = memory
                    memory.enabled = mem_cfg.autosave
                    memory._write_facts([f.rstrip(".") + "." for f in facts])

            # ── Briefing ─────────────────────────────────────────────────
            self.config.ui.user_name = self.input_user_name.text().strip()
            self.config.ui.startup_briefing = self.toggle_briefing.isChecked()
            self.config.ui.briefing_speak = self.toggle_briefing_speak.isChecked()

            # ── Typography settings ──────────────────────────────────────
            new_family = self.font_combo.currentFont().family()
            new_size = self.font_size_slider.value()
            self.config.ui.font_family = new_family
            self.config.ui.font_size = new_size

            # ── Advanced TTS params ──────────────────────────────────────
            self.config.audio.tts_rate  = self._rate_str()
            self.config.audio.tts_pitch = self._pitch_str()
            self.config.audio.tts_volume = self._vol_str()
            if hasattr(self.orchestrator.tts, 'rate'):
                self.orchestrator.tts.rate = self._rate_str()

            self._commit_wallpaper()
            self._commit_code_dir()
            self._initial_font = QFont(QApplication.instance().font()) if QApplication.instance() else QFont()
            self.config.save()
            GlassMessageBox.show_success(self, "Ustawienia", "Ustawienia zostały zapisane.")
            self.accept()


    class LLMWorkerSignals(QObject):
        finished = pyqtSignal()
        token_received = pyqtSignal(str)
        status_changed = pyqtSignal(str)
        error_occurred = pyqtSignal(str)
        bubble_created = pyqtSignal(str, str, bool)
        stream_bubble_created = pyqtSignal(str)


    class LLMWorker(QObject):
        """
        Robust Thread Worker for running LLM & TTS pipeline safely off the Qt GUI thread.
        Uses explicit asyncio event loop creation per execution task to prevent closed loop crashes.
        """
        def __init__(self, orchestrator, prompt: str, attachments: Optional[list] = None):
            super().__init__()
            self.orchestrator = orchestrator
            self.prompt = prompt
            self.attachments = list(attachments or [])
            self.signals = LLMWorkerSignals()
            self.finished = self.signals.finished
            self.token_received = self.signals.token_received
            self.status_changed = self.signals.status_changed
            self.error_occurred = self.signals.error_occurred
            self.bubble_created = self.signals.bubble_created
            self.stream_bubble_created = self.signals.stream_bubble_created

        def run(self):
            import asyncio
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                if self.orchestrator:
                    self.orchestrator.process_query_worker(self.prompt, self, self.attachments or None)
            except Exception as e:
                self.error_occurred.emit(str(e))
            finally:
                try:
                    pending = asyncio.all_tasks(loop)
                    for task in pending:
                        task.cancel()
                    if pending:
                        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                except Exception:
                    pass
                loop.close()
                self.finished.emit()


    STATUS_STYLES = {
        "ONLINE": ("● GOTOWA", "#10B981", "16, 185, 129"),
        "THINKING": ("● MYŚLĘ…", "#F59E0B", "245, 158, 11"),
        "LISTENING": ("● SŁUCHAM", "#34D399", "52, 211, 153"),
        "SPEAKING": ("● MÓWIĘ", "#C084FC", "168, 85, 247"),
        "OFFLINE": ("● BRAK MODELU", "#F87171", "248, 113, 113"),
    }

    STATUS_LINES = {
        "ONLINE": ("F.R.I.D.A.Y. — Status operacyjny: w normie.", "#E2F0FF"),
        "THINKING": ("F.R.I.D.A.Y. — Przetwarzam polecenie…", "#FDE68A"),
        "LISTENING": ("F.R.I.D.A.Y. — Nasłuch aktywny.", "#A7F3D0"),
        "SPEAKING": ("F.R.I.D.A.Y. — Odpowiedź głosowa.", "#E9D5FF"),
        "OFFLINE": ("F.R.I.D.A.Y. — Brak łączności z modelem.", "#FECACA"),
    }

    def _cell_html(label: str, value: str) -> str:
        return (
            "<div align='center'><span style='color:#CBD5E1; font-size:9px; font-weight:600;'>"
            f"{label}</span><br/><span style='color:#FFFFFF; font-size:12px; font-weight:700;'>{value}</span></div>"
        )

    def _format_duration(seconds: float) -> str:
        seconds = int(seconds)
        days, rem = divmod(seconds, 86400)
        hrs, rem = divmod(rem, 3600)
        mins, secs = divmod(rem, 60)
        if days:
            return f"{days} d {hrs:02d}:{mins:02d}"
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"

    MAIN_WINDOW_QSS = """
        QFrame#mainContainer { background: transparent; border: none; }
        QFrame#titleBar { background: transparent; border: none; }
        QLabel#brandLabel {
            color: #F8FAFC; font-size: 17px; font-weight: 300; letter-spacing: 5px;
        }
        QLabel#pill, QPushButton#pillBtn {
            background-color: rgba(255, 255, 255, 0.10);
            border: 1px solid rgba(255, 255, 255, 0.28);
            border-radius: 9px;
            padding: 5px 12px;
            font-size: 12px;
            color: #E2E8F0;
        }
        QPushButton#pillBtn { min-height: 18px; }
        QPushButton#pillBtn:hover { border-color: rgba(255, 255, 255, 0.6); color: #FFFFFF; background-color: rgba(255, 255, 255, 0.16); }
        QPushButton#pillBtn[offline="true"] { border-color: rgba(248, 113, 113, 0.7); color: #FECACA; }
        QPushButton#titleBtn, QPushButton#closeBtn {
            background-color: rgba(255, 255, 255, 0.08);
            color: #F1F5F9;
            border: 1px solid rgba(255, 255, 255, 0.22);
            border-radius: 9px;
            font-size: 14px;
            font-weight: 500;
        }
        QPushButton#titleBtn:hover { background-color: rgba(255, 255, 255, 0.20); border-color: rgba(255, 255, 255, 0.55); }
        QPushButton#closeBtn:hover { background-color: rgba(239, 68, 68, 0.85); border-color: #EF4444; color: #FFFFFF; }

        QLabel.panelTitle { color: #F1F5F9; font-size: 12px; font-weight: 600; letter-spacing: 0.5px; }
        QLabel.statName { color: #CBD5E1; font-size: 11px; }
        QLabel.statValue { color: #FFFFFF; font-size: 11px; font-weight: 600; }
        QLabel.mutedNote { color: #94A3B8; font-size: 11px; }
        QLabel { background: transparent; }
        QPushButton#miniBtn {
            background: transparent; border: none; color: #CBD5E1; font-size: 13px; padding: 0px 2px;
        }
        QPushButton#miniBtn:hover { color: #FFFFFF; }
        QProgressBar {
            background-color: rgba(255, 255, 255, 0.14);
            border: none;
            border-radius: 3px;
        }
        QProgressBar::chunk { background-color: #29ABE2; border-radius: 3px; }
        QProgressBar[level="warn"]::chunk { background-color: #F59E0B; }
        QProgressBar[level="high"]::chunk { background-color: #EF4444; }
        QLabel#loadChip {
            border-radius: 8px; padding: 3px 8px; font-size: 10px; font-weight: 700;
        }

        QLabel#chatTitle { color: #F8FAFC; font-size: 14px; font-weight: 500; letter-spacing: 1px; }
        QLabel#chatState { color: #CBD5E1; font-size: 11px; }
        QPushButton#ghostBtn {
            background-color: rgba(255, 255, 255, 0.08);
            border: 1px solid rgba(255, 255, 255, 0.24);
            color: #E2E8F0;
            border-radius: 9px;
            padding: 5px 12px;
            font-size: 11px;
            font-weight: 500;
        }
        QPushButton#ghostBtn:hover { color: #FFFFFF; border-color: rgba(255, 255, 255, 0.55); background-color: rgba(255, 255, 255, 0.18); }

        QScrollArea#chatScrollArea { background: transparent; border: none; }
        QWidget#chatScrollWidget { background: transparent; }
        QScrollArea#chatScrollArea QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
        QScrollArea#chatScrollArea QScrollBar::handle:vertical { background: rgba(255, 255, 255, 0.28); border-radius: 3px; min-height: 30px; }
        QScrollArea#chatScrollArea QScrollBar::handle:vertical:hover { background: rgba(255, 255, 255, 0.55); }
        QScrollArea#chatScrollArea QScrollBar::add-line:vertical, QScrollArea#chatScrollArea QScrollBar::sub-line:vertical,
        QScrollArea#chatScrollArea QScrollBar::add-page:vertical, QScrollArea#chatScrollArea QScrollBar::sub-page:vertical {
            height: 0px; background: none;
        }

        QLabel#introTitle { color: #F8FAFC; font-size: 15px; font-weight: 500; letter-spacing: 3px; }
        QLabel#introCore { color: #CBD5E1; font-size: 12px; letter-spacing: 1px; }
        QLabel#introSubtitle { color: #F8FAFC; font-size: 19px; font-weight: 300; }

        QPushButton#actionBtn, QPushButton#actionBtnPurple {
            background-color: rgba(255, 255, 255, 0.10);
            border: 1px solid rgba(255, 255, 255, 0.28);
            color: #F1F5F9;
            border-radius: 9px;
            padding: 0px 12px;
            font-size: 13px;
            font-weight: 500;
        }
        QPushButton#actionBtn:hover { background-color: rgba(41, 171, 226, 0.55); border-color: #7DD3FC; color: #FFFFFF; }
        QPushButton#actionBtn[active="false"] { background-color: rgba(255, 255, 255, 0.04); border-color: rgba(255, 255, 255, 0.16); color: #94A3B8; }
        QPushButton#actionBtn[active="false"]:hover { color: #FFFFFF; border-color: rgba(255, 255, 255, 0.5); }
        QPushButton#actionBtn:disabled, QPushButton#actionBtnPurple:disabled { color: #64748B; border-color: rgba(255, 255, 255, 0.10); background-color: transparent; }
        QPushButton#actionBtnPurple { background-color: rgba(168, 85, 247, 0.18); border-color: rgba(216, 180, 254, 0.45); color: #F3E8FF; }
        QPushButton#actionBtnPurple:hover { background-color: rgba(168, 85, 247, 0.6); color: #FFFFFF; border-color: #D8B4FE; }
        QPushButton#actionBtn[listening="true"] { background-color: rgba(16, 185, 129, 0.40); border-color: #6EE7B7; color: #FFFFFF; }
        QPushButton#actionBtn[listening="true"]:hover { background-color: rgba(239, 68, 68, 0.55); border-color: #FCA5A5; }
        QPushButton#micMenuBtn {
            background-color: rgba(255, 255, 255, 0.10); border: 1px solid rgba(255, 255, 255, 0.28);
            color: #F1F5F9; border-radius: 9px; font-size: 12px; padding: 0px;
        }
        QPushButton#micMenuBtn:hover { background-color: rgba(41, 171, 226, 0.55); border-color: #7DD3FC; }
        QPushButton#micMenuBtn::menu-indicator { image: none; width: 0px; }
        QLabel#safetyLbl { color: #E2E8F0; font-size: 12px; font-weight: 500; }
        QTextEdit#inputField {
            background-color: rgba(8, 16, 30, 0.40);
            border: 1px solid rgba(255, 255, 255, 0.26);
            border-radius: 10px;
            color: #FFFFFF;
            padding: 4px 8px;
            selection-background-color: #29ABE2;
        }
        QTextEdit#inputField:focus { border-color: rgba(125, 211, 252, 0.9); }
        QPushButton#sendBtn {
            background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1E63B6, stop:1 #29ABE2);
            border: 1px solid rgba(255, 255, 255, 0.35); color: #FFFFFF;
            border-radius: 10px; font-size: 14px; font-weight: 700; padding: 0px 16px;
        }
        QPushButton#sendBtn:hover { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2575D0, stop:1 #47BCF0); }
        QPushButton#sendBtn[busy="true"] { background-color: rgba(239, 68, 68, 0.9); color: #FFFFFF; }
        QPushButton#sendBtn[busy="true"]:hover { background-color: #F87171; }
        QLabel#hintLbl { color: #94A3B8; font-size: 10px; }
        QLabel#errorBanner {
            background-color: rgba(220, 38, 38, 0.92);
            color: #ffffff;
            border: 1px solid rgba(248, 113, 113, 0.8);
            border-radius: 10px;
            padding: 8px 14px;
            font-size: 12px;
            font-weight: bold;
        }
        QLabel#errorBanner[kind="info"] { background-color: rgba(3, 105, 161, 0.95); border-color: #38BDF8; }
    """

    GLASS_MENU_QSS = """
        QMenu { background-color: rgba(14, 24, 42, 0.96); color: #F1F5F9; border: 1px solid rgba(255, 255, 255, 0.25);
                border-radius: 10px; padding: 6px; }
        QMenu::item { padding: 7px 16px 7px 10px; border-radius: 6px; }
        QMenu::item:selected { background-color: rgba(41, 171, 226, 0.55); }
        QMenu::separator { height: 1px; background: rgba(255, 255, 255, 0.15); margin: 4px 6px; }
        QMenu::indicator { width: 14px; height: 14px; margin-left: 4px; }
    """

    def _repolish(widget):
        widget.style().unpolish(widget)
        widget.style().polish(widget)


    class FridayWindow(QMainWindow):
        """Frameless desktop window for F.R.I.D.A.Y."""
        signal_set_status = pyqtSignal(str)
        signal_append_bubble = pyqtSignal(str, str, bool)
        signal_create_stream_bubble = pyqtSignal(str)
        signal_append_stream_chunk = pyqtSignal(str)
        signal_start_listening = pyqtSignal()
        signal_stop_listening = pyqtSignal()
        signal_request_confirmation = pyqtSignal(str, str, object)
        signal_set_busy = pyqtSignal(bool)
        signal_stats = pyqtSignal(object)
        signal_show_window = pyqtSignal()
        signal_ollama_status = pyqtSignal(object)
        signal_module_status = pyqtSignal(object)
        signal_set_clipboard = pyqtSignal(str)
        signal_continuous_state = pyqtSignal(bool)
        signal_open_system_care = pyqtSignal(str)
        signal_wallpaper = pyqtSignal(str)
        signal_settings_page = pyqtSignal(str)

        FULL_MIN_SIZE = (960, 600)
        WELCOME_WIDTH = (600, 420)   # greeting glass box: full / compact mode
        COMPACT_MIN_SIZE = (440, 520)

        def __init__(self, main_orchestrator=None):
            super().__init__()
            self.orchestrator = main_orchestrator
            self.hud_mode = False
            self.active_stream_bubble = None
            self.active_threads = []  # Retains strong references to active QThread instances to prevent premature GC
            self.error_banner = None
            self._busy = False
            self._status = "ONLINE"
            self._closing = False
            self._force_quit = False
            self._tray_hint_shown = False
            self._hidden_for_capture = False
            self._conversation_started = False
            self._stick_bottom = True
            self._query_count = 0
            self._session_start = time.time()
            self._cpu_prev = None
            self._stats_running = False
            self._full_size = None
            self._last_saved_geometry = None
            self._nvidia_smi = shutil.which("nvidia-smi")
            self.resize_helper = FramelessResizeHelper(self)
            self.drag_handler = WindowDragHandler(self)

            self.signal_set_status.connect(self._slot_set_status)
            self.signal_append_bubble.connect(self._slot_append_bubble)
            self.signal_create_stream_bubble.connect(self._slot_create_stream_bubble)
            self.signal_append_stream_chunk.connect(self._slot_append_stream_chunk)
            self.signal_start_listening.connect(self._slot_start_listening)
            self.signal_stop_listening.connect(self._slot_stop_listening)
            self.signal_request_confirmation.connect(self._slot_request_confirmation)
            self.signal_set_busy.connect(self._slot_set_busy)
            self.signal_stats.connect(self._on_stats)
            self.signal_show_window.connect(self._slot_show_window)
            self.signal_ollama_status.connect(self._on_ollama_status)
            self.signal_module_status.connect(self._on_module_status)
            self.signal_set_clipboard.connect(lambda text: QApplication.clipboard().setText(text))
            self.signal_continuous_state.connect(self._slot_continuous_state)
            self.signal_open_system_care.connect(self._slot_open_system_care)
            self.signal_wallpaper.connect(self._slot_wallpaper)
            self.signal_settings_page.connect(lambda page: self.open_settings_dialog(page=page))
            self._system_window = None
            self._continuous = False
            self._modules_running = False
            if self.orchestrator is not None and hasattr(self.orchestrator, "clipboard_setter"):
                self.orchestrator.clipboard_setter = self.signal_set_clipboard.emit

            self.init_ui()
            self.setup_system_tray()
            self.restore_window_position()
            QTimer.singleShot(300, self._check_ollama_async)
            if self.orchestrator and getattr(self.cfg.audio, "continuous_listening", False):
                QTimer.singleShot(2500, lambda: threading.Thread(
                    target=self.orchestrator.set_continuous_listening, args=(True, False), daemon=True).start())
            if self.orchestrator and getattr(self.cfg.ui, "startup_briefing", True):
                QTimer.singleShot(600, self.run_briefing_async)

        @property
        def cfg(self):
            return self.orchestrator.config if self.orchestrator else None

        # ── UI construction ───────────────────────────────────────────────

        def _panel(self, title: str):
            panel = GlassFrame(radius=12.0)
            panel.setProperty("class", "hudPanel")
            lay = QVBoxLayout(panel)
            lay.setContentsMargins(14, 12, 14, 12)
            lay.setSpacing(8)
            hdr = QHBoxLayout()
            lbl = QLabel(title)
            lbl.setProperty("class", "panelTitle")
            hdr.addWidget(lbl)
            hdr.addStretch()
            lay.addLayout(hdr)
            return panel, lay, hdr

        def _stat_row(self, layout, name: str, value: str):
            row = QHBoxLayout()
            lbl_name = QLabel(name)
            lbl_name.setProperty("class", "statName")
            lbl_val = QLabel(value)
            lbl_val.setProperty("class", "statValue")
            row.addWidget(lbl_name)
            row.addStretch()
            row.addWidget(lbl_val)
            layout.addLayout(row)
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            bar.setRange(0, 100)
            bar.setValue(0)
            layout.addWidget(bar)
            return lbl_val, bar

        def _cells(self, layout, labels):
            grid = QGridLayout()
            grid.setContentsMargins(0, 4, 0, 0)
            cells = []
            for i, name in enumerate(labels):
                lbl = QLabel(_cell_html(name, "—"))
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                grid.addWidget(lbl, 0, i)
                cells.append(lbl)
            layout.addLayout(grid)
            return cells

        def _action_button(self, text: str, tooltip: str, object_name: str = "actionBtn"):
            btn = QPushButton(text)
            btn.setObjectName(object_name)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(36)
            btn.setToolTip(tooltip)
            return btn

        def init_ui(self):
            self.setWindowTitle("F.R.I.D.A.Y. - Asystent systemowy")
            self.resize(1280, 780)
            self.setMinimumSize(*self.FULL_MIN_SIZE)

            base_dir = Path(__file__).parent.resolve()
            icon_paths = [
                base_dir / "resources" / "friday-assistant.svg",
                base_dir / "resources" / "friday-assistant.png",
                Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "friday-assistant.svg",
                Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "friday-assistant.png",
            ]
            for ip in icon_paths:
                if ip.exists():
                    self.setWindowIcon(QIcon(str(ip)))
                    break

            flags = Qt.WindowType.FramelessWindowHint
            if not self.cfg or getattr(self.cfg.ui, "always_on_top", True):
                flags |= Qt.WindowType.WindowStaysOnTopHint
            self.setWindowFlags(flags)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

            self.central_widget = QWidget(self)
            self.setCentralWidget(self.central_widget)
            main_layout = QVBoxLayout(self.central_widget)
            main_layout.setContentsMargins(6, 6, 6, 6)

            ui_cfg = getattr(self.cfg, "ui", None)
            bg = background_image_path(self.cfg)
            self.container = BackdropFrame(bg, dim=float(getattr(ui_cfg, "background_dim", 0.62) or 0.62),
                                           mark_path=DEFAULT_MARK if bg == DEFAULT_BACKGROUND else None)
            self.container.setObjectName("mainContainer")
            self.container.setStyleSheet(MAIN_WINDOW_QSS)
            self.container_layout = QVBoxLayout(self.container)
            self.container_layout.setContentsMargins(0, 0, 0, 0)
            self.container_layout.setSpacing(0)

            # --- Title bar ---
            self.title_bar = DraggableTitleBar()
            self.title_bar.setObjectName("titleBar")
            self.title_bar.setFixedHeight(56)
            title_layout = QHBoxLayout(self.title_bar)
            title_layout.setContentsMargins(18, 8, 14, 8)
            title_layout.setSpacing(10)

            self.title_label = QLabel("F.R.I.D.A.Y.")
            self.title_label.setObjectName("brandLabel")

            self.status_badge = QLabel()
            self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

            self.model_pill = QPushButton("Łącze: … // Ollama")
            self.model_pill.setObjectName("pillBtn")
            self.model_pill.setCursor(Qt.CursorShape.PointingHandCursor)
            self.model_pill.setToolTip("Aktywny model Ollama — kliknij, aby zmienić")
            self.model_pill.clicked.connect(self.open_settings_dialog)

            self.clock_pill = QLabel()
            self.clock_pill.setObjectName("pill")
            self.clock_pill.setStyleSheet("color: #E2E8F0;")

            self.settings_btn = QPushButton("⚙")
            self.settings_btn.setObjectName("titleBtn")
            self.settings_btn.setFixedSize(34, 34)
            self.settings_btn.setToolTip("Panel ustawień")
            self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.settings_btn.clicked.connect(self.open_settings_dialog)

            self.hud_btn = QPushButton("⊟")
            self.hud_btn.setObjectName("titleBtn")
            self.hud_btn.setFixedSize(34, 34)
            self.hud_btn.setToolTip("Tryb kompaktowy (Ctrl+Space)")
            self.hud_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.hud_btn.clicked.connect(self.toggle_hud_mode)

            self.min_btn = QPushButton("–")
            self.min_btn.setObjectName("titleBtn")
            self.min_btn.setFixedSize(34, 34)
            self.min_btn.setToolTip("Minimalizuj")
            self.min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.min_btn.clicked.connect(self.showMinimized)

            self.close_btn = QPushButton("✕")
            self.close_btn.setObjectName("closeBtn")
            self.close_btn.setFixedSize(34, 34)
            self.close_btn.setToolTip("Zamknij")
            self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.close_btn.clicked.connect(self.close)

            self.status_badge.hide()   # kept for state bookkeeping; the status line below shows the state
            self.status_line = StatusLineWidget()

            title_layout.addWidget(self.title_label)
            title_layout.addWidget(self.clock_pill)
            title_layout.addWidget(self.status_line, stretch=1)
            title_layout.addWidget(self.model_pill)
            title_layout.addWidget(self.settings_btn)
            title_layout.addWidget(self.hud_btn)
            title_layout.addWidget(self.min_btn)
            title_layout.addWidget(self.close_btn)
            self.container_layout.addWidget(self.title_bar)

            # --- Content: left sidebar + chat ---
            content_widget = QWidget()
            content_layout = QHBoxLayout(content_widget)
            content_layout.setContentsMargins(16, 14, 16, 12)
            content_layout.setSpacing(16)

            self.left_col = QWidget()
            self.left_col.setFixedWidth(280)
            left_layout = QVBoxLayout(self.left_col)
            left_layout.setContentsMargins(0, 0, 0, 0)
            left_layout.setSpacing(12)

            # Panel: system resources
            sys_panel, sys_lay, _ = self._panel("🖥️ Zasoby systemu")
            self.lbl_cpu_pct, self.bar_cpu = self._stat_row(sys_lay, "Procesor", "—")
            self.lbl_ram_pct, self.bar_ram = self._stat_row(sys_lay, "Pamięć RAM", "—")
            self.lbl_c1, self.lbl_c2, self.lbl_c3 = self._cells(sys_lay, ["CPU", "RAM", "DYSK /"])
            left_layout.addWidget(sys_panel)

            # Panel: GPU
            gpu_panel, gpu_lay, _ = self._panel("🎮 Karta graficzna")
            self.lbl_gpu_pct, self.bar_gpu = self._stat_row(gpu_lay, "Obciążenie GPU", "—")
            self.lbl_vram_pct, self.bar_vram = self._stat_row(gpu_lay, "Pamięć VRAM", "—")
            self.lbl_g1, self.lbl_g2, self.lbl_g3 = self._cells(gpu_lay, ["LOAD", "VRAM", "TEMP"])
            if not self._nvidia_smi:
                note = QLabel("Brak danych — nie znaleziono nvidia-smi.")
                note.setProperty("class", "mutedNote")
                note.setWordWrap(True)
                gpu_lay.addWidget(note)
            left_layout.addWidget(gpu_panel)

            # Panel: uptime / load
            up_panel, up_lay, up_hdr = self._panel("⏱️ Czas pracy systemu")
            self.lbl_up_time = QLabel("—")
            self.lbl_up_time.setStyleSheet("color: #E2E8F0; font-family: 'JetBrains Mono', monospace; font-size: 11px;")
            up_hdr.addWidget(self.lbl_up_time)
            self.lbl_session, self.lbl_queries = self._cells(up_lay, ["SESJA F.R.I.D.A.Y.", "ZAPYTANIA"])
            self.bar_load = QProgressBar()
            self.bar_load.setTextVisible(False)
            self.bar_load.setFixedHeight(6)
            up_lay.addWidget(self.bar_load)
            self.lbl_load = QLabel("Obciążenie: —")
            self.lbl_load.setObjectName("loadChip")
            up_lay.addWidget(self.lbl_load)
            left_layout.addWidget(up_panel)

            # Panel: module health
            mod_panel, mod_lay, _ = self._panel("🧩 Status modułów")
            self.modules_grid = QGridLayout()
            self.modules_grid.setHorizontalSpacing(8)
            self.modules_grid.setVerticalSpacing(3)
            mod_lay.addLayout(self.modules_grid)
            self._module_rows = {}
            left_layout.addWidget(mod_panel)
            left_layout.addStretch()

            self.left_scroll = QScrollArea()
            self.left_scroll.setWidget(self.left_col)
            self.left_scroll.setWidgetResizable(True)
            self.left_scroll.setFixedWidth(self.left_col.width() + 10)
            self.left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.left_scroll.setStyleSheet(
                "QScrollArea { background: transparent; border: none; }"
                "QScrollArea > QWidget > QWidget { background: transparent; }"
                "QScrollBar:vertical { background: transparent; width: 6px; }"
                "QScrollBar::handle:vertical { background: rgba(255, 255, 255, 0.22); border-radius: 3px; }"
                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            )
            content_layout.addWidget(self.left_scroll)

            # --- Chat column ---
            chat_col = QWidget()
            chat_lay = QVBoxLayout(chat_col)
            chat_lay.setContentsMargins(0, 0, 0, 0)
            chat_lay.setSpacing(8)

            chat_hdr = QHBoxLayout()
            chat_hdr.setContentsMargins(4, 0, 4, 0)
            chat_hdr.setSpacing(8)
            self.mini_orb = CentralAiCoreOrbWidget(size=30)
            lbl_conv = QLabel("Rozmowa z F.R.I.D.A.Y.")
            lbl_conv.setObjectName("chatTitle")
            self.chat_state_lbl = QLabel("")
            self.chat_state_lbl.setObjectName("chatState")
            btn_clear = QPushButton("🧹 Nowa rozmowa")
            btn_clear.setObjectName("ghostBtn")
            btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_clear.setToolTip("Wyczyść czat i kontekst modelu (Ctrl+L)")
            btn_clear.clicked.connect(self.on_clear_chat_clicked)
            btn_export = QPushButton("📥 Eksport")
            btn_export.setObjectName("ghostBtn")
            btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_export.setToolTip("Zapisz rozmowę do pliku tekstowego w katalogu domowym")
            btn_export.clicked.connect(self.on_export_chat_clicked)
            chat_hdr.addWidget(self.mini_orb)
            chat_hdr.addWidget(lbl_conv)
            chat_hdr.addWidget(self.chat_state_lbl)
            chat_hdr.addStretch()
            chat_hdr.addWidget(btn_clear)
            chat_hdr.addWidget(btn_export)
            chat_lay.addLayout(chat_hdr)

            self.chat_scroll = QScrollArea()
            self.chat_scroll.setObjectName("chatScrollArea")
            self.chat_scroll.setWidgetResizable(True)
            self.chat_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.chat_widget = QWidget()
            self.chat_widget.setObjectName("chatScrollWidget")
            self.chat_layout = QVBoxLayout(self.chat_widget)
            self.chat_layout.setContentsMargins(10, 10, 10, 10)
            self.chat_layout.setSpacing(10)
            self.chat_layout.addStretch()

            # Empty-state intro: animated core, greeting and quick actions
            self.intro_widget = QWidget()
            intro_lay = QVBoxLayout(self.intro_widget)
            intro_lay.setContentsMargins(0, 0, 0, 0)
            intro_lay.setSpacing(6)
            self.orb_widget = CentralAiCoreOrbWidget(size=200)
            self.waveform_widget = self.orb_widget  # Alias for compatibility with waveform state calls
            self.center_title = QLabel("F.R.I.D.A.Y.")
            self.center_title.setObjectName("introTitle")
            self.center_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            core_lbl = QLabel("A.I. Core")
            core_lbl.setObjectName("introCore")
            core_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hour = time.localtime().tm_hour
            greeting = "Dzień dobry" if 5 <= hour < 18 else ("Dobry wieczór" if hour < 23 else "Witaj")
            user_name = str(getattr(ui_cfg, "user_name", "") or "").strip()
            self.center_status = QLabel(f"{greeting}{', ' + user_name if user_name else ''}. "
                                        "Wszystkie systemy są skalibrowane i gotowe.\nCzekam na Twoje polecenie.")
            self.center_status.setObjectName("introSubtitle")
            self.center_status.setWordWrap(True)
            self.welcome_box = GlassFrame(radius=12.0, tint=(255, 255, 255, 34), border_alpha=90)
            welcome_lay = QVBoxLayout(self.welcome_box)
            welcome_lay.setContentsMargins(24, 16, 24, 18)
            welcome_lay.addWidget(self.center_status)
            # a fixed width lets the word-wrapped greeting compute its real height (no clipped lines)
            self.welcome_box.setFixedWidth(self.WELCOME_WIDTH[0])
            self.hero_dashboard = HeroDashboard()
            self.hero_dashboard.action_triggered.connect(self.on_hero_action_clicked)
            intro_lay.addWidget(self.orb_widget, 0, Qt.AlignmentFlag.AlignHCenter)
            intro_lay.addWidget(self.center_title)
            intro_lay.addWidget(core_lbl)
            intro_lay.addSpacing(10)
            intro_lay.addWidget(self.welcome_box, 0, Qt.AlignmentFlag.AlignHCenter)
            intro_lay.addSpacing(14)
            intro_lay.addWidget(self.hero_dashboard)
            # never squeeze the intro (core clipped, greeting cut) — the chat area scrolls instead
            self.intro_widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            self.chat_layout.addWidget(self.intro_widget)
            self.chat_layout.addStretch()

            self.chat_scroll.setWidget(self.chat_widget)
            sb = self.chat_scroll.verticalScrollBar()
            sb.valueChanged.connect(self._on_scroll_value)
            sb.rangeChanged.connect(self._on_scroll_range)
            chat_lay.addWidget(self.chat_scroll, stretch=1)

            # --- Bottom action & input panel ---
            bottom_panel = GlassFrame(radius=14.0)
            bottom_panel.setObjectName("bottomPanel")
            bottom_lay = QVBoxLayout(bottom_panel)
            bottom_lay.setContentsMargins(12, 10, 12, 8)
            bottom_lay.setSpacing(8)

            actions_row = QHBoxLayout()
            actions_row.setSpacing(8)
            self.mic_btn = self._action_button("🎤 Mów", "Zadaj pytanie głosem (rozpoznawanie mowy)")
            self.mic_btn.clicked.connect(self.on_mic_clicked)
            # ▾ next to „Mów”: one-shot dictation or always-on listening
            self.mic_menu_btn = self._action_button("▾", "Opcje mikrofonu: jedno polecenie lub nasłuch cały czas")
            self.mic_menu_btn.setObjectName("micMenuBtn")
            self.mic_menu_btn.setFixedWidth(28)
            mic_menu = QMenu(self.mic_menu_btn)
            mic_menu.setStyleSheet(GLASS_MENU_QSS)
            act_once = mic_menu.addAction("🎤  Mów teraz — jedno polecenie")
            act_once.triggered.connect(self.on_mic_clicked)
            mic_menu.addSeparator()
            self.act_continuous = mic_menu.addAction("🔁  Nasłuch cały czas")
            self.act_continuous.setCheckable(True)
            self.act_continuous.setToolTip("Każde wypowiedziane zdanie trafia do F.R.I.D.A.Y.; mikrofon czeka, gdy ona odpowiada")
            self.act_continuous.toggled.connect(self.on_continuous_toggled)
            self.mic_menu_btn.setMenu(mic_menu)
            self.tts_btn = self._action_button("🔊 Czytanie", "Włącz / wyłącz czytanie odpowiedzi na głos")
            self.tts_btn.clicked.connect(self.on_tts_clicked)
            self.vision_btn = self._action_button("📸 Analiza ekranu", "Zrób zrzut ekranu i poproś model o jego analizę")
            self.vision_btn.clicked.connect(self.on_vision_clicked)
            self.btn_cam_ctrl = self.vision_btn
            self.system_btn = self._action_button("🛠️ System", "System: zasoby na żywo, czyszczenie, autostart, usługi, procesy, "
                                                               "deinstalator, repozytoria zypper")
            self.system_btn.clicked.connect(lambda: self._slot_open_system_care(""))
            self.attach_btn = self._action_button("📎 Plik", "Dołącz obraz, wideo albo model 3D do analizy "
                                                            "(możesz też wkleić obraz Ctrl+V lub przeciągnąć plik na pole)")
            self.attach_btn.clicked.connect(self.on_attach_clicked)
            self.image_btn = self._action_button("🎨 Grafika", "Wygeneruj grafikę z opisu wpisanego w polu")
            self.image_btn.clicked.connect(self.on_generate_image_clicked)
            self.reel_btn = self._action_button("🎬 Rolka", "Złóż pionową rolkę 1080×1920 z dołączonych zdjęć "
                                                          "(tekst z pola = napis na filmie)")
            self.reel_btn.clicked.connect(self.on_make_reel_clicked)
            self._attachments: list = []
            self._action_texts = {
                self.mic_btn: ("🎤 Mów", "🎤"),
                self.vision_btn: ("📸 Analiza ekranu", "📸"),
                self.system_btn: ("🛠️ System", "🛠️"),
                self.attach_btn: ("📎 Plik", "📎"),
                self.image_btn: ("🎨 Grafika", "🎨"),
                self.reel_btn: ("🎬 Rolka", "🎬"),
            }
            mic_group = QHBoxLayout()
            mic_group.setSpacing(2)
            mic_group.addWidget(self.mic_btn)
            mic_group.addWidget(self.mic_menu_btn)
            actions_row.addLayout(mic_group)
            for b in (self.tts_btn, self.vision_btn, self.attach_btn, self.image_btn, self.reel_btn, self.system_btn):
                actions_row.addWidget(b)
            actions_row.addStretch()

            self.lbl_safety = QLabel("🛡️ Bezpiecznik")
            self.lbl_safety.setObjectName("safetyLbl")
            self.lbl_safety.setToolTip("Niebezpieczne komendy (rm, dd, systemctl stop…) wymagają potwierdzenia")
            safety_on = bool(getattr(self.cfg.executor, "require_confirmation", True)) if self.cfg else True
            self.safety_toggle = QToggleSwitch(checked=safety_on)
            self.safety_toggle.setToolTip(self.lbl_safety.toolTip())
            self.safety_toggle.toggled.connect(self.on_safety_toggled)
            actions_row.addWidget(self.lbl_safety)
            actions_row.addWidget(self.safety_toggle)
            bottom_lay.addLayout(actions_row)

            self.attach_row_widget = QWidget()
            self.attach_row = QHBoxLayout(self.attach_row_widget)
            self.attach_row.setContentsMargins(0, 0, 0, 0)
            self.attach_row.setSpacing(6)
            self.attach_row.addStretch()
            self.attach_row_widget.setVisible(False)
            bottom_lay.addWidget(self.attach_row_widget)

            input_row = QHBoxLayout()
            input_row.setSpacing(8)
            self.input_field = PromptTextEdit()
            self.input_field.setObjectName("inputField")
            self.input_field.setStyleSheet("")
            self.input_field.send_requested.connect(self.on_enter_pressed)
            self.input_field.files_attached.connect(self.add_attachments)
            self.slash_popup = SlashPopup(self.container)
            self.slash_popup.accepted.connect(self._accept_slash)
            self._slash_keys = _SlashKeys(self)
            self.input_field.installEventFilter(self._slash_keys)
            self.input_field.textChanged.connect(self._update_slash_popup)
            self.send_btn = QPushButton("Wyślij  ↑")
            self.send_btn.setObjectName("sendBtn")
            self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.send_btn.setFixedHeight(42)
            self.send_btn.setMinimumWidth(104)
            self.send_btn.clicked.connect(self.on_send_clicked)
            input_row.addWidget(self.input_field, stretch=1)
            input_row.addWidget(self.send_btn, 0, Qt.AlignmentFlag.AlignBottom)
            bottom_lay.addLayout(input_row)

            self.hint_lbl = QLabel("Enter — wyślij  ·  Shift+Enter — nowa linia  ·  Esc — przerwij  ·  Ctrl+L — nowa rozmowa  ·  Ctrl+Space — tryb kompaktowy")
            self.hint_lbl.setObjectName("hintLbl")
            bottom_lay.addWidget(self.hint_lbl)
            chat_lay.addWidget(bottom_panel)

            content_layout.addWidget(chat_col, stretch=1)
            self.container_layout.addWidget(content_widget, stretch=1)

            grip_layout = QHBoxLayout()
            grip_layout.setContentsMargins(0, 0, 4, 4)
            grip_layout.addStretch()
            grip_layout.addWidget(QSizeGrip(self.container))
            self.container_layout.addLayout(grip_layout)
            main_layout.addWidget(self.container)

            self.refresh_tts_button()
            self._slot_set_status("ONLINE")

            # Shortcuts
            self.shortcut = QShortcut(QKeySequence("Ctrl+Space"), self)
            self.shortcut.activated.connect(self.toggle_hud_mode)
            QShortcut(QKeySequence("Ctrl+L"), self).activated.connect(self.on_clear_chat_clicked)
            QShortcut(QKeySequence("Escape"), self).activated.connect(self.on_escape)

            # Timers: clock/session every second, stats every 2 s
            self.clock_timer = QTimer(self)
            self.clock_timer.timeout.connect(self._tick_clock)
            self.clock_timer.start(1000)
            self._tick_clock()

            self.stats_timer = QTimer(self)
            self.stats_timer.timeout.connect(self.update_live_stats)
            self.stats_timer.start(2000)
            self.update_live_stats()

            self.modules_timer = QTimer(self)
            self.modules_timer.timeout.connect(self._refresh_modules_async)
            self.modules_timer.start(30000)
            QTimer.singleShot(1500, self._refresh_modules_async)


            self.input_field.setFocus()

        # ── Live data: clock, stats, Ollama ─────────────────────

        def _tick_clock(self):
            self.clock_pill.setText(time.strftime("%H:%M:%S  ·  %d.%m.%Y"))
            self.lbl_session.setText(_cell_html("SESJA F.R.I.D.A.Y.", _format_duration(time.time() - self._session_start)))
            self.lbl_queries.setText(_cell_html("ZAPYTANIA", str(self._query_count)))

        def update_live_stats(self):
            if self._stats_running or not self.isVisible():
                return
            self._stats_running = True
            threading.Thread(target=self._collect_stats, daemon=True).start()

        def _collect_stats(self):
            data = {}
            try:
                try:
                    with open("/proc/stat", "r") as f:
                        vals = [int(x) for x in f.readline().split()[1:]]
                    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                    total = sum(vals)
                    prev, self._cpu_prev = self._cpu_prev, (idle, total)
                    if prev and total > prev[1]:
                        data["cpu"] = max(0, min(100, int(round(100.0 * (1.0 - (idle - prev[0]) / (total - prev[1]))))))
                except Exception:
                    pass
                try:
                    meminfo = {}
                    with open("/proc/meminfo", "r") as f:
                        for line in f:
                            key, val = line.split(":", 1)
                            meminfo[key] = int(val.split()[0])
                    mem_total = meminfo["MemTotal"]
                    mem_used = mem_total - meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
                    data["ram"] = (mem_used / 1048576.0, mem_total / 1048576.0, int(mem_used * 100 / mem_total))
                except Exception:
                    pass
                try:
                    du = shutil.disk_usage("/")
                    data["disk"] = (du.used / 1073741824.0, du.total / 1073741824.0)
                except Exception:
                    pass
                try:
                    data["load"] = (os.getloadavg()[0], os.cpu_count() or 1)
                    with open("/proc/uptime", "r") as f:
                        data["uptime"] = float(f.read().split()[0])
                except Exception:
                    pass
                if self._nvidia_smi:
                    try:
                        res = subprocess.run(
                            [self._nvidia_smi, "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                             "--format=csv,noheader,nounits"],
                            capture_output=True, text=True, timeout=3,
                        )
                        parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")] if res.returncode == 0 else []
                        if len(parts) >= 4:
                            data["gpu"] = (int(float(parts[0])), float(parts[1]) / 1024.0, float(parts[2]) / 1024.0, int(float(parts[3])))
                    except Exception:
                        pass
                self.signal_stats.emit(data)
            finally:
                self._stats_running = False

        def _set_bar(self, bar, value: int):
            value = max(0, min(100, int(value)))
            bar.setValue(value)
            level = "high" if value >= 90 else ("warn" if value >= 75 else "ok")
            if bar.property("level") != level:
                bar.setProperty("level", level)
                _repolish(bar)

        def _on_stats(self, d):
            if "cpu" in d:
                self._set_bar(self.bar_cpu, d["cpu"])
                self.lbl_cpu_pct.setText(f"{d['cpu']}%")
                self.lbl_c1.setText(_cell_html("CPU", f"{d['cpu']}%"))
            if "ram" in d:
                used, total, pct = d["ram"]
                self._set_bar(self.bar_ram, pct)
                self.lbl_ram_pct.setText(f"{used:.1f} / {total:.0f} GB")
                self.lbl_c2.setText(_cell_html("RAM", f"{pct}%"))
            if "disk" in d:
                used, total = d["disk"]
                self.lbl_c3.setText(_cell_html("DYSK /", f"{used:.0f}/{total:.0f} GB"))
            if "gpu" in d:
                load, vram_used, vram_total, temp = d["gpu"]
                self._set_bar(self.bar_gpu, load)
                self.lbl_gpu_pct.setText(f"{load}%")
                self._set_bar(self.bar_vram, int(vram_used * 100 / max(vram_total, 0.01)))
                self.lbl_vram_pct.setText(f"{vram_used:.1f} / {vram_total:.0f} GB")
                self.lbl_g1.setText(_cell_html("LOAD", f"{load}%"))
                self.lbl_g2.setText(_cell_html("VRAM", f"{vram_used:.1f} GB"))
                self.lbl_g3.setText(_cell_html("TEMP", f"{temp}°C"))
            if "uptime" in d:
                self.lbl_up_time.setText(_format_duration(d["uptime"]))
            if "load" in d:
                load1, cpus = d["load"]
                pct = int(min(100, load1 * 100 / cpus))
                self._set_bar(self.bar_load, pct)
                if pct < 50:
                    word, color, rgb = "Niskie", "#34D399", "16, 185, 129"
                elif pct < 80:
                    word, color, rgb = "Umiarkowane", "#FACC15", "234, 179, 8"
                else:
                    word, color, rgb = "Wysokie", "#F87171", "239, 68, 68"
                self.lbl_load.setText(f"Obciążenie: {word}  ·  load {load1:.2f} / {cpus} rdzeni")
                self.lbl_load.setStyleSheet(
                    f"color: {color}; background-color: rgba({rgb}, 0.1); border: 1px solid rgba({rgb}, 0.35);"
                )

        def _refresh_modules_async(self):
            if self._modules_running or not self.orchestrator or not hasattr(self.orchestrator, "module_status"):
                return
            self._modules_running = True

            def run():
                try:
                    self.signal_module_status.emit(self.orchestrator.module_status())
                except Exception as e:
                    self.signal_module_status.emit({"Moduły": (False, str(e))})
                finally:
                    self._modules_running = False

            threading.Thread(target=run, daemon=True).start()

        def _on_module_status(self, status):
            for row, (name, (ok, detail)) in enumerate(status.items()):
                if name not in self._module_rows:
                    dot = QLabel("●")
                    lbl = QLabel(name)
                    lbl.setProperty("class", "statName")
                    val = QLabel()
                    val.setProperty("class", "statValue")
                    val.setWordWrap(False)
                    val.setMaximumWidth(170)
                    self.modules_grid.addWidget(dot, row, 0)
                    self.modules_grid.addWidget(lbl, row, 1)
                    self.modules_grid.addWidget(val, row, 2, Qt.AlignmentFlag.AlignRight)
                    self._module_rows[name] = (dot, val)
                dot, val = self._module_rows[name]
                dot.setStyleSheet(f"color: {'#34D399' if ok else '#F87171'}; font-size: 11px;")
                detail = str(detail)
                val.setToolTip(detail)
                val.setText(val.fontMetrics().elidedText(detail, Qt.TextElideMode.ElideMiddle, 165))

        def _check_ollama_async(self):
            if not self.orchestrator:
                return

            def run():
                ok, models = False, []
                try:
                    ok = self.orchestrator.llm.check_connection()
                    models = self.orchestrator.llm.list_models() if ok else []
                except Exception:
                    pass
                self.signal_ollama_status.emit({"ok": ok, "models": models})

            threading.Thread(target=run, daemon=True).start()

        def run_briefing_async(self, speak: bool = True):
            """Welcome briefing: greeting + system health, shown in chat and spoken."""
            if not self.orchestrator or not hasattr(self.orchestrator, "startup_briefing"):
                return
            self._slot_set_status("THINKING")
            self.chat_state_lbl.setText("·  Przygotowuję briefing: pogoda i stan systemu…")

            def run():
                try:
                    b = self.orchestrator.startup_briefing(speak=speak)
                    self.append_bubble("F.R.I.D.A.Y.", b["markdown"])
                    if getattr(self.orchestrator.tts, "xtts_fallback", False):
                        self.append_bubble("SYSTEM", "ℹ️ Wybrany głos (Zofia) jest teraz niedostępny — brak sieci lub "
                                                     "zależności — więc mówię lokalnym głosem (gosia).")
                except Exception as e:
                    self.append_bubble("SYSTEM", f"⚠️ Nie udało się przygotować briefingu: {e}")
                finally:
                    if self._status == "THINKING":
                        self.set_status("ONLINE")

            threading.Thread(target=run, name="briefing", daemon=True).start()

        def _on_ollama_status(self, info):
            llm = self.orchestrator.llm
            problem = None
            if not info.get("ok"):
                problem = (
                    f"⚠️ Serwer Ollama nie odpowiada pod {llm.host}.\n"
                    "Uruchom go poleceniem: sudo systemctl start ollama — do tego czasu nie mogę odpowiadać."
                )
            elif info.get("models") and llm.model not in info["models"]:
                problem = (
                    f"⚠️ Model „{llm.model}” nie jest pobrany w Ollama.\n"
                    f"Dostępne: {', '.join(info['models'])}. Zmień model w Ustawieniach (⚙) lub pobierz go tam."
                )
            self.model_pill.setText(f"Łącze: {'brak' if problem else 'aktywne'} // {llm.model}")
            self.model_pill.setProperty("offline", "true" if problem else "false")
            _repolish(self.model_pill)
            if problem and not getattr(self.cfg.ui, "startup_briefing", True):
                self.append_bubble("SYSTEM", problem)

        # ── Window geometry, dragging, compact mode ──────────────────────

        def mousePressEvent(self, event):
            if not self.resize_helper.handle_mouse_press(event):
                super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            if not self.resize_helper.handle_mouse_move(event):
                super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            if not self.resize_helper.handle_mouse_release(event):
                super().mouseReleaseEvent(event)
            self.save_window_position()

        def save_window_position(self):
            if not self.orchestrator or self.isMaximized() or self.isMinimized():
                return
            ui = self.orchestrator.config.ui
            geo = (self.pos().x(), self.pos().y(), self.width(), self.height())
            if geo == self._last_saved_geometry:
                return
            self._last_saved_geometry = geo
            ui.pos_x, ui.pos_y = geo[0], geo[1]
            if not self.hud_mode:
                ui.width, ui.height = geo[2], geo[3]
            self.orchestrator.config.save()

        def restore_window_position(self):
            if not self.orchestrator:
                return
            from PyQt6.QtGui import QGuiApplication
            ui = self.orchestrator.config.ui
            x = getattr(ui, "pos_x", -1)
            y = getattr(ui, "pos_y", -1)
            w = getattr(ui, "width", 1280)
            h = getattr(ui, "height", 780)
            screen = QGuiApplication.primaryScreen()
            if screen:
                avail = screen.availableGeometry()
                w = min(w, avail.width())
                h = min(h, avail.height())
            if w > 200 and h > 100:
                self.resize(max(w, self.FULL_MIN_SIZE[0]), max(h, self.FULL_MIN_SIZE[1]))
            if x >= 0 and y >= 0:
                target_rect = QRect(x, y, w, h)
                if any(s.availableGeometry().intersects(target_rect) for s in QGuiApplication.screens()):
                    self.move(x, y)
                elif screen:
                    self.move(screen.availableGeometry().center() - self.rect().center())

        def toggle_maximized(self):
            if self.isMaximized():
                self.showNormal()
            else:
                self.showMaximized()

        def toggle_hud_mode(self):
            self.hud_mode = not self.hud_mode
            compact = self.hud_mode
            if compact:
                if self.isMaximized():
                    self.showNormal()
                self._full_size = self.size()
            for w in (self.left_scroll, self.clock_pill, self.model_pill, self.hint_lbl, self.lbl_safety,
                      self.chat_state_lbl):
                w.setVisible(not compact)
            for btn, (full, short) in self._action_texts.items():
                btn.setText(short if compact else full)
            self._fit_action_labels()
            self.refresh_tts_button()
            self.refresh_mic_button()
            self.hud_btn.setText("⊞" if compact else "⊟")
            self.hud_btn.setToolTip(("Tryb pełny" if compact else "Tryb kompaktowy") + " (Ctrl+Space)")
            if not getattr(self, "_intro_collapsed", False):
                self.orb_widget.setFixedSize(*( (170, 170) if compact else (200, 200) ))
            self.welcome_box.setFixedWidth(self.WELCOME_WIDTH[1 if compact else 0])
            self.hero_dashboard.set_compact(compact)
            if compact:
                self.setMinimumSize(*self.COMPACT_MIN_SIZE)
                self.resize(540, 760)
            else:
                self.setMinimumSize(*self.FULL_MIN_SIZE)
                size = self._full_size or QSize(1280, 780)
                self.resize(max(size.width(), self.FULL_MIN_SIZE[0]), max(size.height(), self.FULL_MIN_SIZE[1]))

        def apply_wallpaper(self, path: Optional[str], dim: Optional[float] = None):
            """Live background change: '' / missing file → the krzywińskidev.pl logo (with the K mark for compact mode)."""
            p = Path(path).expanduser() if path else DEFAULT_BACKGROUND
            if not p.is_file():
                p = DEFAULT_BACKGROUND
            self.container.set_image(p, dim, mark_path=DEFAULT_MARK if p == DEFAULT_BACKGROUND else None)
            for g in self.container.findChildren(GlassFrame):
                g.update()

        # ── "/" suggestions ────────────────────────────────────────────────────
        def _update_slash_popup(self):
            import slash_commands
            from PyQt6 import sip
            popup = getattr(self, "slash_popup", None)
            if popup is None or sip.isdeleted(popup) or sip.isdeleted(self.input_field):
                return                                   # the window is being torn down
            text = self.input_field.toPlainText()
            items = slash_commands.suggest(text, "gui", limit=8)
            if not items or (len(items) == 1 and items[0][0] == text.strip() and not items[0][1]):
                self.slash_popup.hide()
                return
            self.slash_popup.set_items(items)
            field_pos = self.input_field.mapTo(self.container, QPoint(0, 0))
            rows = [self.slash_popup.list.sizeHintForRow(i) for i in range(min(8, len(items)))]
            height = sum(rows) + 12 + self.slash_popup.hint.sizeHint().height() + 12
            width = max(360, min(self.input_field.width(), 680))
            self.slash_popup.setGeometry(field_pos.x(), max(8, field_pos.y() - height - 10), width, height)
            self.slash_popup.show()
            self.slash_popup.raise_()

        def _accept_slash(self, completion: str):
            import slash_commands
            if not completion:
                return
            cmd = slash_commands.BY_NAME.get(completion.split(" ")[0])
            needs_more = bool(cmd and (cmd.args.startswith("<") or (cmd.subs and " " not in completion)))
            text = completion + (" " if needs_more or (cmd and cmd.args) else "")
            self.input_field.setPlainText(text)
            cursor = self.input_field.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.input_field.setTextCursor(cursor)
            self.input_field.setFocus()
            if not text.endswith(" "):
                self.slash_popup.hide()

        def wallpaper_command(self, mode: str):
            """Thread-safe: 'open' | 'next' | 'random' | 'default' (from chat / voice)."""
            self.signal_wallpaper.emit(mode)

        def _slot_wallpaper(self, mode: str):
            if mode == "open":
                self.open_wallpaper_settings()
                return
            import wallpapers
            ui = self.cfg.ui
            path = "" if mode == "default" else wallpapers.pick(str(getattr(ui, "background_image", "") or ""), mode)
            if path is None:
                return
            ui.background_image = wallpapers.config_value(path) if path else ""
            self.apply_wallpaper(ui.background_image, float(getattr(ui, "background_dim", 0.62) or 0.62))
            self.cfg.save()

        def open_wallpaper_settings(self):
            self.open_settings_dialog(page="Tapeta")

        def open_settings_dialog(self, page: str = ""):
            from PyQt6.QtGui import QGuiApplication
            dialog = SettingsDialog(self, self.orchestrator)
            if page:
                for i in range(dialog.nav_list.count()):
                    if page in dialog.nav_list.item(i).text():
                        dialog.nav_list.setCurrentRow(i)
                        break
            dialog.resize(820, 640)
            screen_geo = QGuiApplication.primaryScreen().availableGeometry()
            parent_geo = self.geometry()
            x = parent_geo.x() + (parent_geo.width() - dialog.width()) // 2
            y = parent_geo.y() + (parent_geo.height() - dialog.height()) // 2
            x = max(screen_geo.left() + 20, min(x, screen_geo.right() - dialog.width() - 20))
            y = max(screen_geo.top() + 20, min(y, screen_geo.bottom() - dialog.height() - 20))
            dialog.move(x, y)
            dialog.exec()
            if self.orchestrator:
                self.model_pill.setText(f"Łącze: … // {self.orchestrator.llm.model}")
                self._check_ollama_async()
            self.refresh_tts_button()

        # ── Status, busy state, bubbles (all thread-safe via signals) ────

        def set_status(self, text: str):
            self.signal_set_status.emit(text)

        def set_busy(self, busy: bool):
            self.signal_set_busy.emit(busy)

        def append_bubble(self, sender: str, text: str, is_html: bool = False):
            self.signal_append_bubble.emit(sender, text, is_html)

        def create_stream_bubble(self, sender: str):
            self.signal_create_stream_bubble.emit(sender)

        def append_stream_chunk(self, chunk: str):
            self.signal_append_stream_chunk.emit(chunk)

        def start_listening(self):
            self.signal_start_listening.emit()

        def stop_listening(self):
            self.signal_stop_listening.emit()

        def _status_sentence(self, st: str) -> str:
            if st == "THINKING":
                return "Analizuję i przygotowuję odpowiedź…"
            if st == "LISTENING":
                return "Słucham — mów teraz…"
            if st == "SPEAKING":
                return "Odczytuję odpowiedź na głos…"
            if st == "OFFLINE":
                return "Brak połączenia z modelem"
            if self.orchestrator and getattr(self.orchestrator, "wake_listener", None):
                return "Gotowa — napisz polecenie lub powiedz „Friday”"
            return "Gotowa — napisz polecenie"

        def _slot_set_status(self, text: str):
            st = (text or "ONLINE").upper()
            self._status = st
            label, color, rgb = STATUS_STYLES.get(st, (f"● {st}", "#38BDF8", "56, 189, 248"))
            self.status_badge.setText(label)
            self.status_badge.setStyleSheet(
                f"background-color: rgba({rgb}, 0.12); color: {color}; border: 1px solid rgba({rgb}, 0.35);"
                "border-radius: 12px; padding: 4px 12px; font-size: 11px; font-weight: bold;"
            )
            self.orb_widget.set_state(st)
            self.mini_orb.set_state(st)
            self.chat_state_lbl.setText("·  " + self._status_sentence(st))
            line, line_color = STATUS_LINES.get(st, (f"F.R.I.D.A.Y. — Status: {st.lower()}.", "#E2F0FF"))
            self.status_line.set_text(line, line_color)

        def _slot_set_busy(self, busy: bool):
            self._busy = busy
            self.send_btn.setText("■  Stop" if busy else "Wyślij  ↑")
            self.send_btn.setToolTip("Przerwij generowanie (Esc)" if busy else "Wyślij (Enter)")
            self.send_btn.setProperty("busy", "true" if busy else "false")
            _repolish(self.send_btn)
            self.mic_btn.setEnabled(not busy)
            self.vision_btn.setEnabled(not busy)
            if not busy:
                self._finish_active_stream()

        def _set_conversation_started(self, started: bool):
            if started == self._conversation_started:
                return
            self._conversation_started = started
            self.intro_widget.setVisible(not started)
            if not started:
                self._collapse_intro(False)

        def _collapse_intro(self, collapsed: bool = True):
            """A message arrived before the user said anything (briefing, warnings): shrink the welcome screen to a
            small core so the message is in view; the full welcome screen returns with a new conversation."""
            if collapsed == getattr(self, "_intro_collapsed", False):
                return
            self._intro_collapsed = collapsed
            self.welcome_box.setVisible(not collapsed)
            self.hero_dashboard.setVisible(not collapsed)
            side = 120 if collapsed else (170 if self.hud_mode else 200)
            self.orb_widget.setFixedSize(side, side)
            if collapsed:
                self._scroll_to_bottom()

        def _on_scroll_value(self, value: int):
            sb = self.chat_scroll.verticalScrollBar()
            self._stick_bottom = value >= sb.maximum() - 40

        def _on_scroll_range(self, _min: int, maximum: int):
            if not self._conversation_started and not getattr(self, "_intro_collapsed", False):
                # welcome screen: show the core from the top
                self.chat_scroll.verticalScrollBar().setValue(0)
            elif self._stick_bottom:
                self.chat_scroll.verticalScrollBar().setValue(maximum)

        def _scroll_to_bottom(self):
            self._stick_bottom = True
            QTimer.singleShot(30, lambda: self.chat_scroll.verticalScrollBar().setValue(
                self.chat_scroll.verticalScrollBar().maximum()
            ))

        def _finish_active_stream(self):
            if self.active_stream_bubble is not None:
                try:
                    self.active_stream_bubble.finish_stream()
                except RuntimeError:
                    pass
                self.active_stream_bubble = None

        def _slot_start_listening(self):
            self.input_field.clear()
            self.input_field.setPlaceholderText("Słucham… mów teraz…")
            self.mic_btn.setText("🎙️ Słucham…" if not self.hud_mode else "🎙️")
            self._slot_set_status("LISTENING")

        def _slot_stop_listening(self):
            self.input_field.setPlaceholderText("Zadaj pytanie, poproś o kod lub wydaj polecenie...")
            self.refresh_mic_button()
            if self._status == "LISTENING":
                self._slot_set_status("ONLINE")

        def _slot_append_bubble(self, sender: str, text: str, is_html: bool = False):
            if sender in ("Użytkownik", "GŁOS"):
                self._set_conversation_started(True)
                self._scroll_to_bottom()
            elif not self._conversation_started:
                self._collapse_intro()   # e.g. the morning briefing: keep the core, show the message in view
            # Side bubbles (tool output, wake word, warnings) may arrive mid-stream; the active
            # stream keeps receiving tokens until a new stream starts or the query finishes.
            bubble = ChatBubbleWidget(sender, text, is_html=is_html)
            self.chat_layout.addWidget(bubble)

        def _slot_create_stream_bubble(self, sender: str):
            # Reuse an existing still-empty stream bubble (a cut round or an empty-response retry)
            # instead of stacking blank bubbles in the chat.
            if self.active_stream_bubble is not None and not self.active_stream_bubble.full_text:
                self.active_stream_bubble.sender_name = sender
                return
            self._finish_active_stream()
            self._set_conversation_started(True)
            bubble = ChatBubbleWidget(sender, text="", streaming=True)
            self.active_stream_bubble = bubble
            self.chat_layout.addWidget(bubble)

        def _slot_append_stream_chunk(self, chunk: str):
            if self.active_stream_bubble is not None:
                self.active_stream_bubble.append_chunk(chunk)

        # ── Safety confirmation (called from worker threads) ─────────────

        def request_safety_confirmation(self, command: str, reason: str) -> bool:
            if threading.current_thread() is threading.main_thread():
                return self._exec_confirmation(command, reason)
            holder = {"event": threading.Event(), "result": False}
            self.signal_request_confirmation.emit(command, reason, holder)
            while not holder["event"].wait(0.25):
                if self._closing:
                    return False
            return holder["result"]

        def _slot_request_confirmation(self, command: str, reason: str, holder):
            try:
                holder["result"] = self._exec_confirmation(command, reason)
            finally:
                holder["event"].set()

        def _exec_confirmation(self, command: str, reason: str) -> bool:
            if self.isMinimized() or not self.isVisible():
                self.showNormal()
                self.raise_()
            dialog = GlassConfirmationDialog(self, "F.R.I.D.A.Y. Bezpiecznik", command, reason)
            geo = self.geometry()
            dialog.move(geo.x() + (geo.width() - dialog.width()) // 2, geo.y() + (geo.height() - dialog.height()) // 2)
            return dialog.exec() == QDialog.DialogCode.Accepted

        # ── Sending queries ───────────────────────────────────────────────

        def send_query(self, text: str):
            text = text.strip()
            attachments = list(getattr(self, "_attachments", []))
            if not text and attachments:
                text = "Przeanalizuj załączone materiały."
            if not text:
                return
            if self._busy:
                self.show_error_banner("F.R.I.D.A.Y. jeszcze odpowiada — poczekaj albo kliknij Stop (Esc).", kind="info")
                return

            self.input_field.clear()
            self.input_field.setPlaceholderText("Zadaj pytanie, poproś o kod lub wydaj polecenie...")
            if attachments:
                from media_service import kind_of
                thumbs = "".join(f'<img src="{html_lib.escape(p)}" height="72"> ' if kind_of(p) == "image"
                                 else f"📄 {html_lib.escape(Path(p).name)} " for p in attachments)
                self._slot_append_bubble("Użytkownik", f"{html_lib.escape(text)}<br>{thumbs}", True)
                self.clear_attachments()
            else:
                self._slot_append_bubble("Użytkownik", text)
            self._query_count += 1
            self._slot_set_busy(True)

            worker = LLMWorker(self.orchestrator, text, attachments)
            worker_thread = QThread()
            worker.moveToThread(worker_thread)
            thread_ref = (worker_thread, worker)
            self.active_threads.append(thread_ref)

            def cleanup():
                if thread_ref in self.active_threads:
                    self.active_threads.remove(thread_ref)
                self._slot_set_busy(False)
                if self._status not in ("SPEAKING", "LISTENING"):
                    self._slot_set_status("ONLINE")

            worker_thread.started.connect(worker.run)
            worker.finished.connect(worker_thread.quit)
            worker.finished.connect(worker.deleteLater)
            worker_thread.finished.connect(worker_thread.deleteLater)
            worker_thread.finished.connect(cleanup)
            worker.error_occurred.connect(self.on_worker_error)
            worker_thread.start()

        def on_worker_error(self, error_msg: str):
            print(f"[Worker Error]: {error_msg}", file=sys.stderr)
            self.show_error_banner(f"Błąd zapytania: {error_msg}")
            self.set_status("ONLINE")

        def show_error_banner(self, message: str, kind: str = "error"):
            """Transient notification banner under the title bar."""
            try:
                if self.error_banner is None:
                    self.error_banner = QLabel(self.container)
                    self.error_banner.setObjectName("errorBanner")
                    self.error_banner.setWordWrap(True)
                    self.container_layout.insertWidget(1, self.error_banner)
                    self._banner_timer = QTimer(self)
                    self._banner_timer.setSingleShot(True)
                    self._banner_timer.timeout.connect(self.error_banner.hide)
                self.error_banner.setProperty("kind", kind)
                _repolish(self.error_banner)
                self.error_banner.setText(("ℹ️ " if kind == "info" else "⚠️ ") + message)
                self.error_banner.show()
                self._banner_timer.start(6000)
            except Exception as e:
                print(f"[Error Banner Exception]: {e}", file=sys.stderr)

        def on_hero_action_clicked(self, prompt: str):
            self.send_query(prompt)

        def on_enter_pressed(self):
            if self._busy:
                self.show_error_banner("F.R.I.D.A.Y. jeszcze odpowiada — poczekaj albo kliknij Stop (Esc).", kind="info")
                return
            self.send_query(self.input_field.toPlainText())

        def on_send_clicked(self):
            if self._busy:
                self.stop_generation()
                return
            self.send_query(self.input_field.toPlainText())

        def stop_generation(self):
            if self.orchestrator and hasattr(self.orchestrator, "cancel_current"):
                self.orchestrator.cancel_current()
            self.send_btn.setText("…")

        def on_escape(self):
            if self._busy:
                self.stop_generation()
            elif self.orchestrator and self._status == "SPEAKING":
                self.orchestrator.tts.stop()
                self._slot_set_status("ONLINE")

        # ── Action buttons ───────────────────────────────────────────────

        def on_mic_clicked(self):
            if self._continuous:
                self.act_continuous.setChecked(False)   # → on_continuous_toggled turns the mode off
                return
            if self._busy:
                self.show_error_banner("Poczekaj, aż F.R.I.D.A.Y. skończy odpowiadać.", kind="info")
                return
            if self.orchestrator:
                self.orchestrator.trigger_voice_input()

        # ── MediaAgent: attachments, image generation, reels ─────────────
        def add_attachments(self, paths: list):
            from media_service import kind_of
            for p in paths:
                if p in self._attachments or kind_of(p) == "other":
                    continue
                self._attachments.append(p)
                chip = QPushButton()
                chip.setObjectName("ghostBtn")
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                chip.setToolTip(f"{p}\nKliknij, aby usunąć")
                if kind_of(p) == "image":
                    pix = QPixmap(p)
                    if not pix.isNull():
                        chip.setIcon(QIcon(pix.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                                                      Qt.TransformationMode.SmoothTransformation)))
                        chip.setIconSize(QSize(40, 40))
                icon = {"video": "🎞️ ", "model3d": "🧊 "}.get(kind_of(p), "")
                name = Path(p).name
                chip.setText(f"{icon}{name[:18]}{'…' if len(name) > 18 else ''}  ✕")
                chip.clicked.connect(lambda _c=False, path=p, w=chip: self._remove_attachment(path, w))
                self.attach_row.insertWidget(self.attach_row.count() - 1, chip)
            self.attach_row_widget.setVisible(bool(self._attachments))
            if self._attachments:
                self.input_field.setPlaceholderText("Napisz, co zrobić z załącznikami (albo Enter — analiza)…")

        def _remove_attachment(self, path: str, widget):
            if path in self._attachments:
                self._attachments.remove(path)
            widget.deleteLater()
            self.attach_row_widget.setVisible(bool(self._attachments))

        def clear_attachments(self):
            self._attachments = []
            while self.attach_row.count() > 1:
                item = self.attach_row.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            self.attach_row_widget.setVisible(False)

        def on_attach_clicked(self):
            from PyQt6.QtWidgets import QFileDialog
            files, _f = QFileDialog.getOpenFileNames(
                self, "Dołącz pliki dla F.R.I.D.A.Y.", str(Path.home()),
                "Obrazy, wideo, modele 3D (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.mov *.mkv *.webm *.avi "
                "*.obj *.stl *.gltf *.glb);;Wszystkie pliki (*)")
            if files:
                self.add_attachments(files)

        def on_generate_image_clicked(self):
            text = self.input_field.toPlainText().strip()
            if not text:
                self.show_error_banner("Wpisz w polu opis grafiki (np. „logo krzywińskidev w stylu neon”) i kliknij 🎨 Grafika.",
                                       kind="info")
                self.input_field.setFocus()
                return
            self.send_query(f"wygeneruj grafikę: {text}")

        def on_make_reel_clicked(self):
            from media_service import kind_of
            if not any(kind_of(p) == "image" for p in self._attachments):
                from PyQt6.QtWidgets import QFileDialog
                files, _f = QFileDialog.getOpenFileNames(self, "Zdjęcia do rolki", str(Path.home() / "Obrazy"),
                                                         "Obrazy (*.png *.jpg *.jpeg *.webp *.bmp)")
                if not files:
                    return
                self.add_attachments(files)
            caption = self.input_field.toPlainText().strip()
            self.send_query(f"zrób rolkę: {caption}" if caption else "zrób rolkę")

        def on_vision_clicked(self):
            if self._busy or not self.orchestrator:
                return
            self._set_conversation_started(True)
            self._slot_append_bubble("EKRAN", "📸 Przechwytuję ekran… (okno F.R.I.D.A.Y. na chwilę zniknie)")
            self._scroll_to_bottom()
            self._hidden_for_capture = self.isVisible()
            if self._hidden_for_capture:
                self.hide()
            QTimer.singleShot(450, lambda: self.orchestrator.trigger_vision_input(on_captured=self.signal_show_window.emit))

        def _slot_show_window(self):
            if self._hidden_for_capture:
                self._hidden_for_capture = False
                self.show()
                self.raise_()
                self.activateWindow()

        def on_clear_chat_clicked(self):
            if self._busy:
                self.show_error_banner("Nie można wyczyścić rozmowy w trakcie odpowiedzi — najpierw kliknij Stop.", kind="info")
                return
            for i in reversed(range(self.chat_layout.count())):
                item = self.chat_layout.itemAt(i)
                w = item.widget() if item else None
                if isinstance(w, ChatBubbleWidget):
                    self.chat_layout.takeAt(i)
                    w.deleteLater()
            self.active_stream_bubble = None
            if self.orchestrator and hasattr(self.orchestrator, "reset_conversation"):
                self.orchestrator.reset_conversation()
            self._set_conversation_started(False)
            self._collapse_intro(False)   # also when only the briefing was shown (the chat never "started")
            self.show_error_banner("Rozpoczęto nową rozmowę — kontekst modelu został wyczyszczony.", kind="info")

        def on_export_chat_clicked(self):
            try:
                lines = []
                for i in range(self.chat_layout.count()):
                    item = self.chat_layout.itemAt(i)
                    w = item.widget() if item else None
                    if isinstance(w, ChatBubbleWidget):
                        lines.append(f"[{w.sender_lbl.text()}]\n{w.full_text}")
                if not lines:
                    self.show_error_banner("Brak treści do eksportu.", kind="info")
                    return
                export_path = Path.home() / f"friday_rozmowa_{time.strftime('%Y%m%d_%H%M%S')}.txt"
                export_path.write_text("\n\n".join(lines), encoding="utf-8")
                self.show_error_banner(f"Zapisano rozmowę do pliku: {export_path}", kind="info")
            except Exception as e:
                self.show_error_banner(f"Błąd podczas eksportowania rozmowy: {e}")

        def on_continuous_toggled(self, checked: bool):
            if not self.orchestrator or checked == self._continuous:
                return
            # stopping joins the mic thread and saving the config touches disk — keep the GUI thread free
            threading.Thread(target=self.orchestrator.set_continuous_listening, args=(checked,), daemon=True).start()

        def set_continuous_listening_state(self, enabled: bool):
            self.signal_continuous_state.emit(enabled)

        def _slot_continuous_state(self, enabled: bool):
            self._continuous = enabled
            self.act_continuous.blockSignals(True)
            self.act_continuous.setChecked(enabled)
            self.act_continuous.blockSignals(False)
            self.refresh_mic_button()

        def refresh_mic_button(self):
            if self._continuous:
                self.mic_btn.setText("🎙️" if self.hud_mode else "🎙️ Nasłuch")
                self.mic_btn.setToolTip("Nasłuch ciągły włączony — kliknij, aby wyłączyć (albo powiedz „przestań słuchać”)")
            else:
                self.mic_btn.setText(self._action_texts[self.mic_btn][1 if self.hud_mode else 0])
                self.mic_btn.setToolTip("Zadaj pytanie głosem (rozpoznawanie mowy)")
            self.mic_btn.setProperty("listening", "true" if self._continuous else "false")
            _repolish(self.mic_btn)

        SECONDARY_ACTIONS_FULL_WIDTH = 1500     # below this the helper buttons show icons only

        def resizeEvent(self, event):
            super().resizeEvent(event)
            self._fit_action_labels()

        def open_system_care(self, tab: str = ""):
            self.signal_open_system_care.emit(tab or "")

        def _slot_open_system_care(self, tab: str):
            from system_care_window import SystemCareWindow
            care = getattr(self.orchestrator, "system_care", None) if self.orchestrator else None
            if care is None:
                from executor import SystemExecutor
                from core.opensuse_tools import OpenSUSETools
                from system_care import SystemCare
                care = SystemCare(OpenSUSETools(SystemExecutor(confirmation_callback=self.request_safety_confirmation)))
            win = self._system_window
            if win is None or not win.isVisible():
                win = SystemCareWindow(care, tab, parent=self)
                win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
                win.destroyed.connect(lambda *_: setattr(self, "_system_window", None))
                self._system_window = win
            else:
                win.select_tab(tab)
            win.show()
            win.raise_()
            win.activateWindow()

        def _fit_action_labels(self):
            texts = getattr(self, "_action_texts", None)
            if not texts:
                return
            narrow = self.hud_mode or self.width() < self.SECONDARY_ACTIONS_FULL_WIDTH
            for btn in (self.vision_btn, self.attach_btn, self.image_btn, self.reel_btn, self.system_btn):
                full, short = texts[btn]
                btn.setText(short if narrow else full)

        def refresh_tts_button(self):
            on = bool(getattr(self.cfg.audio, "tts_enabled", False)) if self.cfg else False
            if self.hud_mode:
                self.tts_btn.setText("🔊" if on else "🔇")
            else:
                self.tts_btn.setText("🔊 Czytanie: WŁ" if on else "🔇 Czytanie: WYŁ")
            self.tts_btn.setProperty("active", "true" if on else "false")
            _repolish(self.tts_btn)

        def on_tts_clicked(self):
            if not self.orchestrator:
                return
            new_val = not bool(getattr(self.cfg.audio, "tts_enabled", False))
            self.cfg.audio.tts_enabled = new_val
            self.orchestrator.tts.enabled = new_val
            if not new_val:
                self.orchestrator.tts.stop()
            self.cfg.save()
            self.refresh_tts_button()

        def toggle_tts_state(self):
            self.on_tts_clicked()

        def on_safety_toggled(self, checked: bool):
            self.safety_switch_enabled = checked
            if not self.orchestrator:
                return
            self.orchestrator.executor.require_confirmation = checked
            self.cfg.executor.require_confirmation = checked
            self.cfg.save()
            if checked:
                self.append_bubble("BEZPIECZNIK", "🛡️ Bezpiecznik AKTYWNY — niebezpieczne komendy wymagają Twojego potwierdzenia.")
            else:
                self.append_bubble("BEZPIECZNIK", "⚠️ Bezpiecznik WYŁĄCZONY — niebezpieczne komendy będą wykonywane bez pytania!")

        # ── Tray & shutdown ──────────────────────────────────────────────

        def setup_system_tray(self):
            self.tray_icon = None
            try:
                if not QSystemTrayIcon.isSystemTrayAvailable():
                    return
                self.tray_icon = QSystemTrayIcon(self)
                icon = self.windowIcon()
                if icon.isNull():
                    pixmap = QPixmap(32, 32)
                    pixmap.fill(QColor(0, 0, 0, 0))
                    painter = QPainter(pixmap)
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setBrush(QBrush(QColor(56, 189, 248)))
                    painter.drawEllipse(4, 4, 24, 24)
                    painter.end()
                    icon = QIcon(pixmap)
                self.tray_icon.setIcon(icon)
                self.tray_icon.setToolTip("F.R.I.D.A.Y. — asystent systemowy")

                tray_menu = QMenu(self)
                tray_menu.setStyleSheet("""
                    QMenu { background-color: #0d1322; color: #EDEDED; border: 1px solid #1e293b; border-radius: 8px; padding: 4px; }
                    QMenu::item { padding: 6px 14px; }
                    QMenu::item:selected { background-color: #0284c7; border-radius: 4px; }
                """)
                entries = [
                    ("👁️ Pokaż / ukryj okno", self.toggle_visibility),
                    ("⊟ Tryb kompaktowy", self.toggle_hud_mode),
                    ("🌅 Briefing (pogoda i stan systemu)", lambda: self.run_briefing_async()),
                    ("⚙️ Ustawienia", self.open_settings_dialog),
                    ("🖼️ Zmień tapetę", self.open_wallpaper_settings),
                    ("🎤 Zadaj pytanie głosem", self.on_mic_clicked),
                    ("📸 Analiza ekranu", self.on_vision_clicked),
                ]
                for label, slot in entries:
                    act = QAction(label, self)
                    act.triggered.connect(slot)
                    tray_menu.addAction(act)
                tray_menu.addSeparator()
                action_quit = QAction("🚪 Zakończ F.R.I.D.A.Y.", self)
                action_quit.triggered.connect(self.force_quit)
                tray_menu.addAction(action_quit)

                self.tray_icon.setContextMenu(tray_menu)
                self.tray_icon.activated.connect(self.on_tray_activated)
                self.tray_icon.show()
                if getattr(self.cfg.ui, "minimize_to_tray", False) if self.cfg else False:
                    self.close_btn.setToolTip("Zamknij do zasobnika (pełne wyjście: menu ikony w zasobniku)")
            except Exception as e:
                print(f"[Tray Notice]: {e}")
                self.tray_icon = None

        def toggle_visibility(self):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.showNormal()
                self.raise_()
                self.activateWindow()

        def on_tray_activated(self, reason):
            if reason == QSystemTrayIcon.ActivationReason.Trigger:
                self.toggle_visibility()

        def closeEvent(self, event):
            to_tray = (
                not self._force_quit
                and self.tray_icon is not None
                and bool(getattr(self.cfg.ui, "minimize_to_tray", False) if self.cfg else False)
            )
            if to_tray:
                event.ignore()
                self.save_window_position()
                self.hide()
                if not self._tray_hint_shown:
                    self._tray_hint_shown = True
                    self.tray_icon.showMessage("F.R.I.D.A.Y.", "Działam dalej w zasobniku systemowym.",
                                               QSystemTrayIcon.MessageIcon.Information, 3000)
                return
            self.force_quit()
            event.accept()

        def force_quit(self):
            if self._closing:
                return
            self._closing = True
            self._force_quit = True
            self.save_window_position()
            if self.orchestrator:
                try:
                    self.orchestrator.cancel_current()
                except Exception:
                    pass
                try:
                    self.orchestrator.shutdown()
                except Exception:
                    pass
            try:
                QThreadPool.globalInstance().clear()
                QThreadPool.globalInstance().waitForDone(500)
            except Exception:
                pass
            for thread, _worker in list(self.active_threads):
                try:
                    thread.quit()
                    thread.wait(1500)
                except Exception:
                    pass
            if self.tray_icon:
                try:
                    self.tray_icon.hide()
                    self.tray_icon.deleteLater()
                except Exception:
                    pass
            app = QApplication.instance()
            if app:
                app.quit()

else:
    AudioWaveformWidget = None
    ChatBubbleWidget = None
    SettingsDialog = None
    FramelessResizeHelper = None
    QToggleSwitch = None
    setup_application_font = lambda app: None
    class FridayWindow:
        def __init__(self, main_orchestrator=None):
            print("[GUI Notice]: PyQt6 nie jest dostępny. Uruchamianie w trybie CLI.")


import traceback

def global_exception_hook(exctype, value, tb):
    error_msg = "".join(traceback.format_exception(exctype, value, tb))
    print(f"\n[CRITICAL ERROR PREVENTED]:\n{error_msg}", file=sys.stderr)
    if HAS_PYQT and QApplication:
        app = QApplication.instance()
        if app:
            for top_w in app.topLevelWidgets():
                if hasattr(top_w, "show_error_banner"):
                    top_w.show_error_banner(f"Błąd: {value}")
                    break

sys.excepthook = global_exception_hook


def launch_gui(orchestrator=None):
    if not HAS_PYQT:
        return None
    try:
        app = QApplication(sys.argv)
    except Exception as e:
        print(f"[GUI Notice]: Nie można otworzyć połączenia z ekranem GUI ({e}). Przełączanie w tryb 'offscreen'.")
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        try:
            app = QApplication(sys.argv)
        except Exception as ex:
            print(f"[GUI Error]: Błąd wtyczki Qt Platform: {ex}")
            return None
    setup_application_font(app)
    window = FridayWindow(orchestrator)
    window.show()
    return app, window


if __name__ == "__main__":
    if HAS_PYQT:
        app, win = launch_gui()
        sys.exit(app.exec())


