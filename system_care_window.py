#!/usr/bin/env python3
"""
F.R.I.D.A.Y. — okno „System” (system_care_window.py)

Stacer-style system utility for openSUSE, in F.R.I.D.A.Y.'s glass style:
  Zasoby · Czyszczenie · Autostart · Usługi · Procesy · Deinstalator · Repozytoria

Opened from the GUI (🛠️ System button, "otwórz okno system") inside the F.R.I.D.A.Y. process, or standalone:
    python3 system_care_window.py [zakładka]
All work runs in worker threads; every change asks through the same Bezpiecznik as the chat tools
(root actions additionally through polkit). Nothing here talks to the network.
"""
from __future__ import annotations

import colorsys
import os
import sys
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
                             QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
                             QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

from system_care import SystemCare, fmt_bytes

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore

ACCENT = "#29ABE2"
TABS = ("zasoby", "czyszczenie", "autostart", "uslugi", "procesy", "wtle", "deinstalator", "pakiety", "repozytoria")
TAB_ALIASES = {"resources": "zasoby", "dashboard": "zasoby", "pulpit": "zasoby", "cleaner": "czyszczenie",
               "czysc": "czyszczenie", "startup": "autostart", "services": "uslugi", "usługi": "uslugi",
               "processes": "procesy", "uninstaller": "deinstalator", "aplikacje": "deinstalator",
               "repos": "repozytoria", "repo": "repozytoria", "tle": "wtle", "w tle": "wtle", "background": "wtle",
               "packages": "pakiety", "wadliwe": "pakiety", "pkg": "pakiety"}

QSS = f"""
QWidget#sysRoot {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0b1424, stop:1 #142742); }}
QLabel {{ color: #E2E8F0; background: transparent; }}
QLabel#muted {{ color: #94A3B8; font-size: 11px; }}
QLabel#big {{ color: #FFFFFF; font-size: 20px; font-weight: 600; }}
QLabel#cardTitle {{ color: #94A3B8; font-size: 11px; font-weight: 600; letter-spacing: 0.5px; }}
QFrame#panel {{ background-color: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.16); border-radius: 12px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: rgba(255,255,255,0.06); color: #CBD5E1; padding: 7px 14px; margin-right: 4px;
               border: 1px solid rgba(255,255,255,0.14); border-radius: 8px; }}
QTabBar::tab:selected {{ background: rgba(41,171,226,0.55); color: #FFFFFF; border-color: #7DD3FC; }}
QTabBar::tab:hover {{ background: rgba(41,171,226,0.30); }}
QLineEdit, QComboBox, QSpinBox {{ background-color: rgba(8, 16, 30, 0.55); border: 1px solid rgba(255, 255, 255, 0.25);
            border-radius: 8px; color: #FFFFFF; padding: 5px 9px; selection-background-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: #0f1c30; color: #E2E8F0; selection-background-color: {ACCENT}; }}
QPushButton {{ background-color: rgba(255, 255, 255, 0.08); border: 1px solid rgba(255, 255, 255, 0.22); color: #E2E8F0;
              border-radius: 8px; padding: 6px 12px; font-weight: 500; }}
QPushButton:hover {{ background-color: rgba(41, 171, 226, 0.45); border-color: #7DD3FC; color: #FFFFFF; }}
QPushButton:disabled {{ color: #64748B; border-color: rgba(255,255,255,0.08); }}
QPushButton#danger:hover {{ background-color: rgba(239, 68, 68, 0.55); border-color: #FCA5A5; }}
QCheckBox {{ color: #E2E8F0; }}
QTableView::indicator {{ width: 14px; height: 14px; border: 1px solid #64748B; border-radius: 3px; background: #0f172a; }}
QTableView::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QTableWidget {{ background-color: rgba(8, 16, 30, 0.45); alternate-background-color: rgba(255,255,255,0.03);
               border: 1px solid rgba(255, 255, 255, 0.14); border-radius: 10px; color: #E2E8F0; gridline-color: transparent;
               selection-background-color: rgba(41, 171, 226, 0.45); selection-color: #FFFFFF; }}
QHeaderView {{ background-color: #13233a; border: none; }}
QHeaderView::section {{ background-color: #1a2d47; color: #CBD5E1; border: none; border-right: 1px solid rgba(255,255,255,0.06);
                       padding: 5px 8px; font-weight: 600; }}
QTableCornerButton::section {{ background: transparent; border: none; }}
QTextBrowser {{ background-color: rgba(8, 16, 30, 0.55); border: 1px solid rgba(255, 255, 255, 0.16); border-radius: 10px;
               color: #E2E8F0; padding: 8px; }}
QScrollBar:vertical {{ background: transparent; width: 7px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: rgba(255, 255, 255, 0.25); border-radius: 3px; min-height: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar:horizontal {{ background: transparent; height: 7px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: rgba(255, 255, 255, 0.25); border-radius: 3px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
"""


def _axis(v: float) -> str:
    """Compact axis label: 512B, 6.9K, 4.2M, 1.1G (per second)."""
    for unit in ("B", "K", "M", "G"):
        if v < 1024 or unit == "G":
            return f"{v:.0f}{unit}" if unit == "B" or v >= 100 else f"{v:.1f}{unit}"
        v /= 1024
    return f"{v:.1f}G"


def _palette(n: int) -> List[QColor]:
    return [QColor.fromRgbF(*colorsys.hsv_to_rgb((i / max(1, n)) * 0.9, 0.65, 1.0)) for i in range(n)]


class LineChart(QWidget):
    """Last-60-seconds line chart (Stacer "Resources"): one line per series, newest sample on the right."""

    def __init__(self, title: str, percent: bool = True, slots: int = 60, parent=None):
        super().__init__(parent)
        self.title, self.percent, self.slots = title, percent, slots
        self.series: List[List[float]] = []
        self.labels: List[str] = []
        self.colors: List[QColor] = []
        self.setMinimumHeight(150)

    def set_data(self, series: List[List[float]], labels: List[str], colors: Optional[List[QColor]] = None):
        self.series, self.labels = series, labels
        self.colors = colors or _palette(len(series))
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(255, 255, 255, 15))
        p.drawRoundedRect(r, 12, 12)
        p.setPen(QColor("#F1F5F9"))
        f = QFont(self.font()); f.setPointSizeF(9.5); f.setBold(True); p.setFont(f)
        p.drawText(QRectF(r.left() + 12, r.top() + 6, r.width() / 2, 18), Qt.AlignmentFlag.AlignLeft, self.title)
        # legend (wraps on the right half)
        f.setBold(False); f.setPointSizeF(8); p.setFont(f)
        lx, ly = r.left() + r.width() * 0.35, r.top() + 7
        for i, lab in enumerate(self.labels):
            w = p.fontMetrics().horizontalAdvance(lab) + 18
            if lx + w > r.right() - 8:
                lx, ly = r.left() + r.width() * 0.35, ly + 13
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(self.colors[i % len(self.colors)])
            p.drawRoundedRect(QRectF(lx, ly + 3, 8, 8), 2, 2)
            p.setPen(QColor("#CBD5E1"))
            p.drawText(QPointF(lx + 11, ly + 10.5), lab)
            lx += w
        plot = QRectF(r.left() + 44, ly + 20, r.width() - 56, r.bottom() - ly - 30)
        if plot.height() < 20:
            return
        vmax = 100.0 if self.percent else max([1.0] + [max(s) if s else 0 for s in self.series]) * 1.15
        p.setFont(f)
        for k in range(5):
            y = plot.bottom() - plot.height() * k / 4
            p.setPen(QPen(QColor(255, 255, 255, 25), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            v = vmax * k / 4
            p.setPen(QColor("#94A3B8"))
            p.drawText(QRectF(r.left() + 2, y - 7, 40, 14), Qt.AlignmentFlag.AlignRight,
                       f"{v:.0f}%" if self.percent else _axis(v))
        step = plot.width() / max(1, self.slots - 1)
        for i, s in enumerate(self.series):
            if len(s) < 2:
                continue
            path = QPainterPath()
            off = self.slots - len(s)
            for j, v in enumerate(s):
                pt = QPointF(plot.left() + (off + j) * step, plot.bottom() - plot.height() * min(1.0, max(0.0, v / vmax)))
                path.moveTo(pt) if j == 0 else path.lineTo(pt)
            p.setPen(QPen(self.colors[i % len(self.colors)], 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.setPen(QColor("#64748B"))
        p.drawText(QRectF(plot.left(), plot.bottom() + 2, plot.width(), 12), Qt.AlignmentFlag.AlignLeft, "60 s temu")
        p.drawText(QRectF(plot.left(), plot.bottom() + 2, plot.width(), 12), Qt.AlignmentFlag.AlignRight, "teraz")


class _Bridge(QObject):
    done = pyqtSignal(object, object)              # callback, result
    ask = pyqtSignal(str, str, object)             # command, reason, holder


class SystemCareWindow(QDialog):
    def __init__(self, care: SystemCare, tab: str = "", parent=None):
        super().__init__(parent)
        self.care = care
        self.setWindowTitle("F.R.I.D.A.Y. — System")
        self.setObjectName("sysRoot")
        self.setStyleSheet(QSS)
        self.resize(1180, 780)
        self._busy = 0
        self._bridge = _Bridge()
        self._bridge.done.connect(lambda cb, res: cb(res))
        self._bridge.ask.connect(self._slot_ask)
        if care._confirm is None and getattr(care.executor, "confirmation_callback", None) is None:
            care.executor.confirmation_callback = self._confirm_any_thread      # standalone: ask with this window
        care.monitor.start()

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 10)
        head = QHBoxLayout()
        t = QLabel("🛠️  System"); t.setObjectName("big")
        head.addWidget(t)
        head.addStretch()
        self.status = QLabel(""); self.status.setObjectName("muted")
        head.addWidget(self.status)
        root.addLayout(head)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_resources()
        self._build_cleaner()
        self._build_startup()
        self._build_services()
        self._build_processes()
        self._build_background()
        self._build_uninstaller()
        self._build_packages()
        self._build_repos()
        self.tabs.currentChanged.connect(self._on_tab)
        self._loaded = set()
        self.select_tab(tab)

    # ── plumbing ──────────────────────────────────────────────────────────────

    def select_tab(self, tab: str):
        key = TAB_ALIASES.get((tab or "").strip().lower(), (tab or "").strip().lower())
        idx = TABS.index(key) if key in TABS else 0
        self.tabs.setCurrentIndex(idx)
        self._on_tab(idx)

    def _on_tab(self, idx: int):
        if idx in getattr(self, "_loaded", set()):
            return
        self._loaded.add(idx)
        loader = {1: self.scan_cleaner, 2: self.load_startup, 3: self.load_services, 5: self.load_background,
                  6: self.load_apps, 7: self.scan_packages, 8: self.load_repos}.get(idx)
        if loader:
            loader()

    def _run(self, fn: Callable[[], Any], done: Callable[[Any], None], label: str = "Pracuję…"):
        self._busy += 1
        self.status.setText("⏳ " + label)

        def work():
            try:
                res = fn()
            except Exception as ex:          # never lose a worker silently
                res = {"ok": False, "error": f"{type(ex).__name__}: {ex}"}
            self._bridge.done.emit(self._finish(done), res)
        threading.Thread(target=work, daemon=True, name="friday-syscare").start()

    def _finish(self, done):
        def cb(res):
            self._busy = max(0, self._busy - 1)
            if not self._busy:
                self.status.setText("")
            done(res)
        return cb

    def _confirm_any_thread(self, command: str, reason: str) -> bool:
        if threading.current_thread() is threading.main_thread():
            return self._ask(command, reason)
        holder = {"event": threading.Event(), "result": False}
        self._bridge.ask.emit(command, reason, holder)
        holder["event"].wait()
        return holder["result"]

    def _slot_ask(self, command, reason, holder):
        try:
            holder["result"] = self._ask(command, reason)
        finally:
            holder["event"].set()

    def _ask(self, command: str, reason: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("F.R.I.D.A.Y. Bezpiecznik")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(reason)
        box.setDetailedText(command)
        box.setInformativeText(command[:600])
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _say(self, res: Dict[str, Any], title: str = "System"):
        if not isinstance(res, dict):
            return
        text = res.get("message") or res.get("error") or ""
        if res.get("ok"):
            self.status.setText("✔ " + text.splitlines()[0][:140] if text else "✔ Gotowe")
        elif text:
            QMessageBox.information(self, title, ("🛡️ " if res.get("blocked") else "") + text[:3000])

    @staticmethod
    def _table(headers: List[str], stretch: int = -1) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setAlternatingRowColors(True)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        h = t.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        if stretch >= 0:
            h.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        return t

    @staticmethod
    def _item(text: Any, sort_value: Any = None, data: Any = None) -> QTableWidgetItem:
        it = _SortItem(str(text))
        it.sort_value = sort_value if sort_value is not None else str(text).lower()
        if data is not None:
            it.setData(Qt.ItemDataRole.UserRole, data)
        return it

    @staticmethod
    def _selected_data(t: QTableWidget, col: int = 0):
        rows = t.selectionModel().selectedRows()
        if not rows:
            return None
        it = t.item(rows[0].row(), col)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _card(self, title: str):
        f = QFrame(); f.setObjectName("panel")
        lay = QVBoxLayout(f); lay.setContentsMargins(14, 10, 14, 10); lay.setSpacing(2)
        t = QLabel(title.upper()); t.setObjectName("cardTitle")
        v = QLabel("—"); v.setObjectName("big")
        s = QLabel(""); s.setObjectName("muted")
        lay.addWidget(t); lay.addWidget(v); lay.addWidget(s)
        return f, v, s

    # ── Zasoby (dashboard + 60 s charts) ──────────────────────────────────────

    def _build_resources(self):
        w = QWidget(); lay = QVBoxLayout(w); lay.setSpacing(10)
        cards = QHBoxLayout()
        c1, self.v_cpu, self.s_cpu = self._card("Procesor")
        c2, self.v_ram, self.s_ram = self._card("Pamięć RAM")
        c3, self.v_disk, self.s_disk = self._card("Dysk /")
        c4, self.v_sys, self.s_sys = self._card("System")
        for c in (c1, c2, c3, c4):
            cards.addWidget(c, 1)
        lay.addLayout(cards)
        grid = QGridLayout(); grid.setSpacing(10)
        self.ch_cpu = LineChart("Historia CPU — każdy rdzeń")
        self.ch_mem = LineChart("Pamięć i swap")
        self.ch_disk = LineChart("Dysk — odczyt / zapis", percent=False)
        self.ch_net = LineChart("Sieć — pobieranie / wysyłanie", percent=False)
        grid.addWidget(self.ch_cpu, 0, 0, 1, 2)
        grid.addWidget(self.ch_mem, 1, 0); grid.addWidget(self.ch_disk, 1, 1)
        grid.addWidget(self.ch_net, 2, 0, 1, 2)
        grid.setRowStretch(0, 3); grid.setRowStretch(1, 2); grid.setRowStretch(2, 2)
        lay.addLayout(grid, 1)
        self.tabs.addTab(w, "📊 Zasoby")
        try:
            with open("/etc/os-release", encoding="utf-8") as f:
                osr = dict(l.rstrip("\n").split("=", 1) for l in f if "=" in l)
            self._distro = osr.get("PRETTY_NAME", "Linux").strip('"')
        except OSError:
            self._distro = "Linux"
        self._res_timer = QTimer(self)
        self._res_timer.timeout.connect(self.refresh_resources)
        self._res_timer.start(1000)
        QTimer.singleShot(50, self.refresh_resources)

    def refresh_resources(self):
        if self.tabs.currentIndex() != 0 or not self.isVisible():
            return
        h = self.care.monitor.history()
        if not h:
            return
        last = h[-1]
        n_cores = len(last["cores"])
        self.v_cpu.setText(f"{last['cpu']:.0f}%")
        self.s_cpu.setText(f"{n_cores} wątków · load {last['load1']:.2f}")
        self.v_ram.setText(f"{last['mem']:.0f}%")
        self.s_ram.setText(f"{fmt_bytes(last['mem_used'])} / {fmt_bytes(last['mem_total'])} · swap {last['swap']:.0f}%")
        if psutil is not None:
            du = psutil.disk_usage("/")
            self.v_disk.setText(f"{du.percent:.0f}%")
            self.s_disk.setText(f"{fmt_bytes(du.used)} / {fmt_bytes(du.total)} · wolne {fmt_bytes(du.free)}")
            up = time.time() - psutil.boot_time()
            self.v_sys.setText(f"{int(up // 3600)} h {int(up % 3600 // 60)} min")
            self.s_sys.setText(f"{self._distro} · jądro {os.uname().release}")
        self.ch_cpu.set_data([[s["cores"][i] for s in h] for i in range(n_cores)],
                             [f"#{i} {last['cores'][i]:.0f}%" for i in range(n_cores)])
        self.ch_mem.set_data([[s["mem"] for s in h], [s["swap"] for s in h]],
                             [f"RAM {last['mem']:.0f}%", f"swap {last['swap']:.0f}%"], [QColor("#29ABE2"), QColor("#F59E0B")])
        self.ch_disk.set_data([[s["disk_read"] for s in h], [s["disk_write"] for s in h]],
                              [f"odczyt {fmt_bytes(last['disk_read'])}/s", f"zapis {fmt_bytes(last['disk_write'])}/s"],
                              [QColor("#22C55E"), QColor("#EF4444")])
        self.ch_net.set_data([[s["net_rx"] for s in h], [s["net_tx"] for s in h]],
                             [f"↓ {fmt_bytes(last['net_rx'])}/s", f"↑ {fmt_bytes(last['net_tx'])}/s"],
                             [QColor("#38BDF8"), QColor("#A78BFA")])

    # ── Czyszczenie ───────────────────────────────────────────────────────────

    def _build_cleaner(self):
        w = QWidget(); lay = QVBoxLayout(w)
        info = QLabel("Zaznacz, co usunąć, i kliknij „Wyczyść”. Modele AI i dane w użyciu są chronione. "
                      "Pozycje (root) zatwierdzasz hasłem administratora.")
        info.setObjectName("muted"); info.setWordWrap(True)
        lay.addWidget(info)
        self.tbl_clean = self._table(["", "Pozycja", "Rozmiar", "Uwagi"], stretch=3)
        self.tbl_clean.setSortingEnabled(True)
        lay.addWidget(self.tbl_clean, 1)
        row = QHBoxLayout()
        self.lbl_clean_total = QLabel(""); row.addWidget(self.lbl_clean_total)
        row.addStretch()
        b_scan = QPushButton("🔍 Skanuj"); b_scan.clicked.connect(self.scan_cleaner)
        b_all = QPushButton("Zaznacz bezpieczne"); b_all.clicked.connect(self._check_safe)
        self.b_clean = QPushButton("🧹 Wyczyść zaznaczone"); self.b_clean.setObjectName("danger")
        self.b_clean.clicked.connect(self.run_clean)
        for b in (b_scan, b_all, self.b_clean):
            row.addWidget(b)
        lay.addLayout(row)
        self.tabs.addTab(w, "🧹 Czyszczenie")

    def scan_cleaner(self):
        self._run(self.care.scan, self._fill_cleaner, "Skanuję dysk…")

    def _fill_cleaner(self, sc):
        t = self.tbl_clean
        t.setSortingEnabled(False)
        t.setRowCount(0)
        for r in sc.get("items", []):
            if r.get("size") == 0 and not r["protected"]:
                continue
            i = t.rowCount(); t.insertRow(i)
            chk = QTableWidgetItem()
            if r["protected"]:
                chk.setFlags(Qt.ItemFlag.ItemIsEnabled)
                chk.setText("🔒")
            else:
                chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                chk.setCheckState(Qt.CheckState.Checked if r.get("default") else Qt.CheckState.Unchecked)
            chk.setData(Qt.ItemDataRole.UserRole, r["key"])
            t.setItem(i, 0, chk)
            t.setItem(i, 1, self._item(r["label"] + ("  (root)" if r["root"] else "")))
            size = r.get("size")
            t.setItem(i, 2, self._item("chronione" if r["protected"] else ("?" if size is None else fmt_bytes(size)), size or 0))
            t.setItem(i, 3, self._item(r["note"]))
        t.setSortingEnabled(True)
        t.sortItems(2, Qt.SortOrder.DescendingOrder)
        self.lbl_clean_total.setText(f"Do odzyskania: {fmt_bytes(sc.get('total', 0))}")

    def _check_safe(self):
        for i in range(self.tbl_clean.rowCount()):
            it = self.tbl_clean.item(i, 0)
            key = it.data(Qt.ItemDataRole.UserRole)
            if it.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                safe = key in ("thumbnails", "trash", "journal", "coredumps", "zypper") or str(key).startswith("cache:")
                it.setCheckState(Qt.CheckState.Checked if safe and key != "cache:pip" else Qt.CheckState.Unchecked)

    def run_clean(self):
        keys = [self.tbl_clean.item(i, 0).data(Qt.ItemDataRole.UserRole) for i in range(self.tbl_clean.rowCount())
                if self.tbl_clean.item(i, 0).checkState() == Qt.CheckState.Checked]
        if not keys:
            self.status.setText("Nic nie zaznaczono.")
            return

        def done(rep):
            QMessageBox.information(self, "Czyszczenie", SystemCare.clean_text(rep) if "freed" in rep else str(rep.get("error")))
            self.scan_cleaner()
        self._run(lambda: self.care.clean(keys), done, "Czyszczę…")

    # ── Autostart ─────────────────────────────────────────────────────────────

    def _build_startup(self):
        w = QWidget(); lay = QVBoxLayout(w)
        info = QLabel("Programy uruchamiane przy logowaniu. Odznacz, aby wyłączyć (od następnego logowania). "
                      "Autostartem F.R.I.D.A.Y. steruje przełącznik w Ustawieniach.")
        info.setObjectName("muted"); info.setWordWrap(True)
        lay.addWidget(info)
        self.chk_all_startup = QCheckBox("Pokaż też wpisy nie dotyczące GNOME")
        self.chk_all_startup.toggled.connect(self.load_startup)
        lay.addWidget(self.chk_all_startup)
        self.tbl_start = self._table(["Wł.", "Nazwa", "Polecenie", "Źródło"], stretch=2)
        self.tbl_start.itemChanged.connect(self._on_startup_toggled)
        lay.addWidget(self.tbl_start, 1)
        row = QHBoxLayout(); row.addStretch()
        b_add = QPushButton("➕ Dodaj aplikację…"); b_add.clicked.connect(self.add_startup)
        b_del = QPushButton("🗑️ Usuń wpis"); b_del.setObjectName("danger"); b_del.clicked.connect(self.remove_startup)
        b_ref = QPushButton("↻ Odśwież"); b_ref.clicked.connect(self.load_startup)
        for b in (b_add, b_del, b_ref):
            row.addWidget(b)
        lay.addLayout(row)
        self.tabs.addTab(w, "🚀 Autostart")

    def load_startup(self):
        self._run(self.care.list_startup, self._fill_startup, "Wczytuję autostart…")

    def _fill_startup(self, rows):
        t = self.tbl_start
        t.blockSignals(True)
        t.setRowCount(0)
        for r in rows if isinstance(rows, list) else []:
            if not r["applies"] and not self.chk_all_startup.isChecked():
                continue
            i = t.rowCount(); t.insertRow(i)
            chk = QTableWidgetItem()
            if r["id"] == "friday-assistant.desktop":
                chk.setFlags(Qt.ItemFlag.ItemIsEnabled); chk.setText("⚙️")
            else:
                chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                chk.setCheckState(Qt.CheckState.Checked if r["enabled"] else Qt.CheckState.Unchecked)
            chk.setData(Qt.ItemDataRole.UserRole, r["id"])
            t.setItem(i, 0, chk)
            t.setItem(i, 1, self._item(r["name"] + ("" if r["applies"] else "  (nie GNOME)")))
            t.setItem(i, 2, self._item(r["exec"]))
            t.setItem(i, 3, self._item(r["source"]))
        t.blockSignals(False)

    def _on_startup_toggled(self, item: QTableWidgetItem):
        if item.column() != 0:
            return
        desktop_id = item.data(Qt.ItemDataRole.UserRole)
        enabled = item.checkState() == Qt.CheckState.Checked

        def done(res):
            self._say(res, "Autostart")
            self.load_startup()
        self._run(lambda: self.care.set_startup(desktop_id, enabled), done, "Zmieniam autostart…")

    def add_startup(self):
        name, ok = QInputDialog.getText(self, "Dodaj do autostartu", "Nazwa zainstalowanej aplikacji (np. Signal, Thunderbird):")
        if not ok or not name.strip():
            return

        def done(res):
            self._say(res, "Autostart")
            self.load_startup()
        self._run(lambda: self.care.add_startup(name.strip()), done, "Dodaję…")

    def remove_startup(self):
        desktop_id = self._selected_data(self.tbl_start)
        if not desktop_id:
            self.status.setText("Zaznacz wpis na liście.")
            return

        def done(res):
            self._say(res, "Autostart")
            self.load_startup()
        self._run(lambda: self.care.remove_startup(desktop_id), done, "Usuwam…")

    # ── Usługi ────────────────────────────────────────────────────────────────

    def _build_services(self):
        w = QWidget(); lay = QVBoxLayout(w)
        top = QHBoxLayout()
        self.svc_q = QLineEdit(); self.svc_q.setPlaceholderText("Szukaj usługi…")
        self.svc_q.textChanged.connect(self._filter_services)
        self.svc_state = QComboBox(); self.svc_state.addItems(["wszystkie", "działające", "błędy (failed)", "z autostartem"])
        self.svc_state.currentIndexChanged.connect(self.load_services)
        self.svc_user = QCheckBox("usługi użytkownika"); self.svc_user.toggled.connect(self.load_services)
        top.addWidget(self.svc_q, 1); top.addWidget(self.svc_state); top.addWidget(self.svc_user)
        lay.addLayout(top)
        warn = QLabel("⚠️ Zatrzymanie złej usługi może wymagać ponownego uruchomienia komputera.")
        warn.setObjectName("muted"); lay.addWidget(warn)
        self.tbl_svc = self._table(["Usługa", "Stan", "Autostart", "Opis"], stretch=3)
        self.tbl_svc.setSortingEnabled(True)
        self.tbl_svc.sortItems(0, Qt.SortOrder.AscendingOrder)
        lay.addWidget(self.tbl_svc, 1)
        row = QHBoxLayout()
        self.lbl_svc = QLabel(""); self.lbl_svc.setObjectName("muted"); row.addWidget(self.lbl_svc)
        row.addStretch()
        for label, action in (("▶ Start", "start"), ("■ Stop", "stop"), ("↻ Restart", "restart"),
                              ("Włącz autostart", "enable"), ("Wyłącz autostart", "disable")):
            b = QPushButton(label)
            if action in ("stop", "disable"):
                b.setObjectName("danger")
            b.clicked.connect(lambda _=False, a=action: self.service_action(a))
            row.addWidget(b)
        lay.addLayout(row)
        self.tabs.addTab(w, "⚙️ Usługi")
        self._svc_rows: List[Dict[str, Any]] = []

    def load_services(self):
        state = ("all", "running", "failed", "enabled")[self.svc_state.currentIndex()]
        user = self.svc_user.isChecked()
        self._run(lambda: self.care.list_services("", user, state), self._fill_services, "Wczytuję usługi…")

    def _fill_services(self, rows):
        self._svc_rows = rows if isinstance(rows, list) else []
        self._filter_services()

    def _filter_services(self):
        q = self.svc_q.text().strip().lower()
        t = self.tbl_svc
        t.setSortingEnabled(False)
        t.setRowCount(0)
        for r in self._svc_rows:
            if q and q not in r["unit"].lower() and q not in r["description"].lower():
                continue
            i = t.rowCount(); t.insertRow(i)
            t.setItem(i, 0, self._item(r["unit"], data=r["unit"]))
            st = self._item(f"{r['active']} / {r['sub']}")
            st.setForeground(QColor("#22C55E" if r["sub"] == "running" else ("#EF4444" if r["active"] == "failed" else "#94A3B8")))
            t.setItem(i, 1, st)
            t.setItem(i, 2, self._item(r["enabled"] or "–"))
            t.setItem(i, 3, self._item(r["description"]))
        t.setSortingEnabled(True)
        self.lbl_svc.setText(f"{t.rowCount()} z {len(self._svc_rows)}")

    def service_action(self, action: str):
        unit = self._selected_data(self.tbl_svc)
        if not unit:
            self.status.setText("Zaznacz usługę na liście.")
            return
        user = self.svc_user.isChecked()

        def done(res):
            ok = res.get("ok")
            msg = (res.get("stdout") or res.get("stderr") or res.get("error") or "").strip()
            self._say({"ok": ok, "blocked": res.get("blocked"), "message": f"{unit}: {action} — {'OK' if ok else 'błąd'}",
                       "error": f"{unit}: {action} — {msg or 'nie powiodło się'}"}, "Usługi")
            self.load_services()
        self._run(lambda: self.care.os_tools.manage_service(action, unit, user=user), done, f"{action} {unit}…")

    # ── Procesy ───────────────────────────────────────────────────────────────

    def _build_processes(self):
        w = QWidget(); lay = QVBoxLayout(w)
        top = QHBoxLayout()
        self.proc_q = QLineEdit(); self.proc_q.setPlaceholderText("Szukaj procesu (nazwa, polecenie, PID)…")
        self.proc_q.textChanged.connect(self.refresh_processes)
        self.proc_mine = QCheckBox("tylko moje"); self.proc_mine.setChecked(True); self.proc_mine.toggled.connect(self.refresh_processes)
        self.proc_rate = QSpinBox(); self.proc_rate.setRange(1, 10); self.proc_rate.setValue(2); self.proc_rate.setSuffix(" s")
        self.proc_rate.setToolTip("Częstotliwość odświeżania")
        self.proc_rate.valueChanged.connect(lambda v: self._proc_timer.setInterval(v * 1000))
        top.addWidget(self.proc_q, 1); top.addWidget(self.proc_mine); top.addWidget(QLabel("odświeżanie:")); top.addWidget(self.proc_rate)
        lay.addLayout(top)
        self.tbl_proc = self._table(["PID", "Nazwa", "Użytkownik", "CPU %", "RAM", "Stan", "Polecenie"], stretch=6)
        self.tbl_proc.setSortingEnabled(True)
        self.tbl_proc.sortItems(3, Qt.SortOrder.DescendingOrder)
        lay.addWidget(self.tbl_proc, 1)
        row = QHBoxLayout()
        self.lbl_proc = QLabel(""); self.lbl_proc.setObjectName("muted"); row.addWidget(self.lbl_proc)
        row.addStretch()
        b_term = QPushButton("Zakończ proces"); b_term.setObjectName("danger"); b_term.clicked.connect(lambda: self.end_process(False))
        b_kill = QPushButton("Zabij (SIGKILL)"); b_kill.setObjectName("danger"); b_kill.clicked.connect(lambda: self.end_process(True))
        row.addWidget(b_term); row.addWidget(b_kill)
        lay.addLayout(row)
        self.tabs.addTab(w, "📋 Procesy")
        self._proc_timer = QTimer(self)
        self._proc_timer.timeout.connect(self.refresh_processes)
        self._proc_timer.start(2000)
        self._proc_running = False

    def refresh_processes(self):
        if self.tabs.currentIndex() != 4 or not self.isVisible() or self._proc_running:
            return
        self._proc_running = True
        q, mine = self.proc_q.text(), self.proc_mine.isChecked()

        def work():
            try:
                rows = self.care.list_processes(q)
                if mine:
                    import getpass
                    me = getpass.getuser()
                    rows = [r for r in rows if r["user"] == me]
                return rows
            except Exception:
                return []

        def done(rows):
            self._proc_running = False
            self._fill_processes(rows if isinstance(rows, list) else [])
        threading.Thread(target=lambda: self._bridge.done.emit(done, work()), daemon=True).start()

    def _fill_processes(self, rows):
        t = self.tbl_proc
        sel = self._selected_data(t)
        col, order = t.horizontalHeader().sortIndicatorSection(), t.horizontalHeader().sortIndicatorOrder()
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            t.setItem(i, 0, self._item(r["pid"], r["pid"], r["pid"]))
            t.setItem(i, 1, self._item(r["name"]))
            t.setItem(i, 2, self._item(r["user"]))
            t.setItem(i, 3, self._item(f"{r['cpu']:.1f}", r["cpu"]))
            t.setItem(i, 4, self._item(fmt_bytes(r["mem"]), r["mem"]))
            t.setItem(i, 5, self._item(r["status"]))
            t.setItem(i, 6, self._item(r["cmdline"][:200]))
        t.setSortingEnabled(True)
        t.sortItems(col, order)
        if sel is not None:
            for i in range(t.rowCount()):
                if t.item(i, 0).data(Qt.ItemDataRole.UserRole) == sel:
                    t.selectRow(i)
                    break
        self.lbl_proc.setText(f"{len(rows)} procesów")

    def end_process(self, force: bool):
        pid = self._selected_data(self.tbl_proc)
        if pid is None:
            self.status.setText("Zaznacz proces na liście.")
            return
        self._run(lambda: self.care.end_process(pid=pid, force=force), lambda res: self._say(res, "Procesy"), "Kończę proces…")

    # ── W tle ─────────────────────────────────────────────────────────────────

    def _build_background(self):
        w = QWidget(); lay = QVBoxLayout(w)
        info = QLabel("Programy działające bez okna i usługi użytkownika. Części sesji GNOME i F.R.I.D.A.Y. nie da się "
                      "tu zakończyć. Programy z oknem zamykaj normalnie — zapiszą pracę.")
        info.setObjectName("muted"); info.setWordWrap(True)
        lay.addWidget(info)
        top = QHBoxLayout()
        self.bg_all = QCheckBox("Pokaż też chronione i z oknem")
        self.bg_all.toggled.connect(lambda _=False: self._fill_background(self._bg_groups))
        top.addWidget(self.bg_all); top.addStretch()
        lay.addLayout(top)
        self.tbl_bg = self._table(["Program", "Rodzaj", "Proc.", "RAM", "CPU %", "Stan / jednostka"], stretch=5)
        lay.addWidget(self.tbl_bg, 1)
        row = QHBoxLayout()
        self.lbl_bg = QLabel(""); self.lbl_bg.setObjectName("muted"); row.addWidget(self.lbl_bg)
        row.addStretch()
        b_end = QPushButton("⏹ Zakończ zaznaczone"); b_end.setObjectName("danger")
        b_end.clicked.connect(lambda: self.end_background(False))
        b_kill = QPushButton("Wymuś (SIGKILL)"); b_kill.setObjectName("danger")
        b_kill.clicked.connect(lambda: self.end_background(True))
        b_ref = QPushButton("↻ Odśwież"); b_ref.clicked.connect(self.load_background)
        for b in (b_end, b_kill, b_ref):
            row.addWidget(b)
        lay.addLayout(row)
        self.tabs.addTab(w, "🌙 W tle")
        self._bg_groups: List[Dict[str, Any]] = []

    def load_background(self):
        self._run(self.care.background_groups, self._fill_background, "Szukam procesów w tle…")

    def _fill_background(self, groups):
        self._bg_groups = groups if isinstance(groups, list) else []
        t = self.tbl_bg
        t.setRowCount(0)
        kinds = {"service": "usługa użytkownika", "app": "program", "session": "sesja GNOME", "dbus": "usługa D-Bus",
                 "helper": "pomocniczy"}
        shown = 0
        for g in self._bg_groups:
            if not g["background"] and not self.bg_all.isChecked():
                continue
            i = t.rowCount(); t.insertRow(i)
            name = self._item(g["label"], data=g["root"])
            if g["background"]:
                name.setFlags(name.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                name.setCheckState(Qt.CheckState.Unchecked)
            else:
                name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                name.setData(Qt.ItemDataRole.CheckStateRole, None)
            t.setItem(i, 0, name)
            t.setItem(i, 1, self._item(kinds.get(g["kind"], g["kind"])))
            t.setItem(i, 2, self._item(g["count"], g["count"]))
            t.setItem(i, 3, self._item(fmt_bytes(g["mem"]), g["mem"]))
            t.setItem(i, 4, self._item(f"{g['cpu']:.1f}", g["cpu"]))
            unit = re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), g["unit"])
            state = ("bez okna — " + unit) if g["background"] else (g["protected"] or "ma otwarte okno")
            st = self._item(state)
            if not g["background"]:
                for c in range(5):
                    t.item(i, c).setForeground(QColor("#64748B"))
                st.setForeground(QColor("#64748B"))
            t.setItem(i, 5, st)
            shown += 1
        bg = [g for g in self._bg_groups if g["background"]]
        self.lbl_bg.setText(f"W tle: {len(bg)} ({fmt_bytes(sum(g['mem'] for g in bg))} RAM)")

    def end_background(self, force: bool):
        t = self.tbl_bg
        pids = [f"pid:{t.item(r, 0).data(Qt.ItemDataRole.UserRole)}" for r in range(t.rowCount())
                if t.item(r, 0) and t.item(r, 0).checkState() == Qt.CheckState.Checked]
        if not pids:
            self.status.setText("Zaznacz pola przy programach do zakończenia.")
            return

        def done(res):
            self._say(res, "W tle")
            self.load_background()
        self._run(lambda: self.care.end_background(pids, force=force), done, "Kończę procesy w tle…")

    # ── Deinstalator ──────────────────────────────────────────────────────────

    def _build_uninstaller(self):
        w = QWidget(); lay = QVBoxLayout(w)
        self.app_q = QLineEdit(); self.app_q.setPlaceholderText("Szukaj aplikacji…")
        self.app_q.textChanged.connect(self._filter_apps)
        lay.addWidget(self.app_q)
        self.tbl_apps = self._table(["Aplikacja", "Źródło", "Pakiet / ID"], stretch=0)
        self.tbl_apps.setSortingEnabled(True)
        self.tbl_apps.sortItems(0, Qt.SortOrder.AscendingOrder)
        lay.addWidget(self.tbl_apps, 1)
        row = QHBoxLayout()
        self.lbl_apps = QLabel(""); self.lbl_apps.setObjectName("muted"); row.addWidget(self.lbl_apps)
        row.addStretch()
        b_dry = QPushButton("Symulacja usunięcia"); b_dry.clicked.connect(lambda: self.uninstall(True))
        b_rm = QPushButton("🗑️ Odinstaluj"); b_rm.setObjectName("danger"); b_rm.clicked.connect(lambda: self.uninstall(False))
        b_ref = QPushButton("↻ Odśwież"); b_ref.clicked.connect(self.load_apps)
        for b in (b_dry, b_rm, b_ref):
            row.addWidget(b)
        lay.addLayout(row)
        self.tabs.addTab(w, "📦 Deinstalator")
        self._apps: List[Dict[str, Any]] = []

    def load_apps(self):
        self._run(self.care.list_installed_apps, self._fill_apps, "Wczytuję aplikacje…")

    def _fill_apps(self, rows):
        self._apps = rows if isinstance(rows, list) else []
        self._filter_apps()

    def _filter_apps(self):
        q = self.app_q.text().strip().lower()
        t = self.tbl_apps
        t.setSortingEnabled(False)
        t.setRowCount(0)
        names = {"rpm": "rpm (zypper)", "flatpak": "Flatpak (system)", "flatpak-user": "Flatpak (użytkownik)", "local": "lokalny skrót"}
        for a in self._apps:
            if q and q not in a["name"].lower() and q not in a["package"].lower():
                continue
            i = t.rowCount(); t.insertRow(i)
            t.setItem(i, 0, self._item(a["name"], data=a["id"]))
            t.setItem(i, 1, self._item(names.get(a["kind"], a["kind"])))
            t.setItem(i, 2, self._item(a["package"] or "—"))
        t.setSortingEnabled(True)
        self.lbl_apps.setText(f"{t.rowCount()} aplikacji")

    def uninstall(self, dry_run: bool):
        app_id = self._selected_data(self.tbl_apps)
        if not app_id:
            self.status.setText("Zaznacz aplikację na liście.")
            return

        def done(res):
            text = res.get("message") or res.get("error") or ""
            QMessageBox.information(self, "Deinstalator", ("🛡️ " if res.get("blocked") else "") + text[:3000])
            if res.get("ok") and not dry_run:
                self.load_apps()
        self._run(lambda: self.care.uninstall_app(app_id, dry_run=dry_run), done,
                  "Symulacja…" if dry_run else "Odinstalowuję…")

    # ── Pakiety (wadliwe / osierocone / niepotrzebne) ─────────────────────────

    def _build_packages(self):
        w = QWidget(); lay = QVBoxLayout(w)
        self.pkg_summary = QLabel("Kliknij „Sprawdź pakiety” (ok. 15 s, bez hasła).")
        self.pkg_summary.setWordWrap(True)
        self.pkg_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.pkg_summary)
        self.tbl_pkg = self._table(["Pakiet", "Wersja", "Rodzaj", "Ocena"], stretch=3)
        lay.addWidget(self.tbl_pkg, 1)
        row = QHBoxLayout()
        b_scan = QPushButton("🔍 Sprawdź pakiety"); b_scan.clicked.connect(self.scan_packages)
        b_safe = QPushButton("Zaznacz bezpieczne"); b_safe.clicked.connect(self._check_safe_pkgs)
        row.addWidget(b_scan); row.addWidget(b_safe); row.addStretch()
        b_fix = QPushButton("🛠️ Napraw wadliwe"); b_fix.clicked.connect(self.repair_packages)
        b_rm = QPushButton("🗑️ Usuń zaznaczone"); b_rm.setObjectName("danger"); b_rm.clicked.connect(self.remove_packages)
        row.addWidget(b_fix); row.addWidget(b_rm)
        lay.addLayout(row)
        self.tabs.addTab(w, "🩺 Pakiety")

    def scan_packages(self):
        self._run(self.care.scan_packages, self._fill_packages, "Sprawdzam pakiety (ok. 15 s)…")

    def _fill_packages(self, rep):
        if not isinstance(rep, dict) or not rep.get("ok"):
            self.pkg_summary.setText((rep or {}).get("error", "Kontrola nie powiodła się.") if isinstance(rep, dict) else "")
            return
        text = self.care.packages_text(rep)
        self.pkg_summary.setText("\n".join(l for l in text.splitlines() if not l.startswith("   ")))
        t = self.tbl_pkg
        t.setRowCount(0)
        rows = [(o["name"], o["version"], "osierocony", o.get("why", ""), o.get("verdict") in ("remove", "user"),
                 o.get("verdict") == "remove") for o in rep.get("orphans", [])]
        rows += [(u["name"], u["version"], "niepotrzebny", u.get("keep") or "nic go nie wymaga", not u.get("keep"), False)
                 for u in rep.get("unneeded", [])]
        for k, v in rep.get("broken", {}).items():
            rows.append((k, "", "❌ zależności", "brakuje: " + ", ".join(v[:3]), False, False))
        for k, v in rep.get("missing", {}).items():
            rows.append((k, "", "❌ brak plików", f"{len(v)} plików — „Napraw wadliwe” zainstaluje ponownie", False, False))
        for name, ver, kind, why, checkable, safe in rows:
            i = t.rowCount(); t.insertRow(i)
            it = self._item(name, data={"name": name, "safe": safe})
            if checkable:
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Unchecked)
            else:                                       # needed / kept packages cannot even be ticked
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                it.setData(Qt.ItemDataRole.CheckStateRole, None)
            t.setItem(i, 0, it)
            t.setItem(i, 1, self._item(ver))
            t.setItem(i, 2, self._item(kind))
            w = self._item(why)
            if not checkable:
                w.setForeground(QColor("#94A3B8"))
            t.setItem(i, 3, w)

    def _check_safe_pkgs(self):
        t = self.tbl_pkg
        for r in range(t.rowCount()):
            it = t.item(r, 0)
            if it and it.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                safe = (it.data(Qt.ItemDataRole.UserRole) or {}).get("safe")
                it.setCheckState(Qt.CheckState.Checked if safe else Qt.CheckState.Unchecked)

    def remove_packages(self):
        t = self.tbl_pkg
        names = [t.item(r, 0).data(Qt.ItemDataRole.UserRole)["name"] for r in range(t.rowCount())
                 if t.item(r, 0) and t.item(r, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable
                 and t.item(r, 0).checkState() == Qt.CheckState.Checked]
        if not names:
            self.status.setText("Zaznacz pakiety do usunięcia.")
            return

        def done(res):
            QMessageBox.information(self, "Pakiety", ("🛡️ " if res.get("blocked") else "")
                                    + (res.get("message") or res.get("error") or "")[:3000])
            if res.get("ok"):
                self.scan_packages()
        self._run(lambda: self.care.remove_packages(names), done, "Sprawdzam zależności i usuwam…")

    def repair_packages(self):
        def done(res):
            QMessageBox.information(self, "Pakiety", (res.get("message") or res.get("error") or "")[:3000])
            self.scan_packages()
        self._run(self.care.repair_packages, done, "Naprawiam pakiety…")

    # ── Repozytoria ───────────────────────────────────────────────────────────

    def _build_repos(self):
        w = QWidget(); lay = QVBoxLayout(w)
        info = QLabel("Repozytoria zypper. Zmiany wymagają hasła administratora. Przed usunięciem zapisz adres — "
                      "pokażę polecenie przywracające.")
        info.setObjectName("muted"); info.setWordWrap(True)
        lay.addWidget(info)
        self.tbl_repo = self._table(["Alias", "Nazwa", "Włączone", "Autoodśw.", "GPG", "Prio", "Adres"], stretch=6)
        self.tbl_repo.setSortingEnabled(True)
        self.tbl_repo.sortItems(0, Qt.SortOrder.AscendingOrder)
        lay.addWidget(self.tbl_repo, 1)
        row = QHBoxLayout(); row.addStretch()
        for label, action in (("Włącz", "enable"), ("Wyłącz", "disable"), ("Autoodśw. wł.", "autorefresh-on"),
                              ("Autoodśw. wył.", "autorefresh-off"), ("🗑️ Usuń", "remove"), ("↻ Odśwież listę", "")):
            b = QPushButton(label)
            if action in ("disable", "remove"):
                b.setObjectName("danger")
            b.clicked.connect((lambda _=False, a=action: self.repo_action(a)) if action else self.load_repos)
            row.addWidget(b)
        lay.addLayout(row)
        self.tabs.addTab(w, "🗂️ Repozytoria")

    def load_repos(self):
        self._run(self.care.list_repos, self._fill_repos, "Wczytuję repozytoria…")

    def _fill_repos(self, rows):
        t = self.tbl_repo
        t.setSortingEnabled(False)
        t.setRowCount(0)
        for r in rows if isinstance(rows, list) else []:
            i = t.rowCount(); t.insertRow(i)
            t.setItem(i, 0, self._item(r["alias"], data=r["alias"]))
            t.setItem(i, 1, self._item(r["name"]))
            en = self._item("✔" if r["enabled"] else "✖")
            en.setForeground(QColor("#22C55E" if r["enabled"] else "#94A3B8"))
            t.setItem(i, 2, en)
            t.setItem(i, 3, self._item("tak" if r["autorefresh"] else "nie"))
            g = self._item("tak" if r["gpgcheck"] else "NIE")
            if not r["gpgcheck"]:
                g.setForeground(QColor("#EF4444"))
            t.setItem(i, 4, g)
            t.setItem(i, 5, self._item(r["priority"], int(r["priority"]) if str(r["priority"]).isdigit() else 0))
            t.setItem(i, 6, self._item(r["url"]))
        t.setSortingEnabled(True)

    def repo_action(self, action: str):
        alias = self._selected_data(self.tbl_repo)
        if not alias:
            self.status.setText("Zaznacz repozytorium na liście.")
            return

        def done(res):
            text = res.get("message") or res.get("error") or ""
            if res.get("ok") and action == "remove":
                text += f"\n\nPrzywrócenie: zypper ar {res.get('url', '')} {alias}"
            QMessageBox.information(self, "Repozytoria", ("🛡️ " if res.get("blocked") else "") + text[:3000])
            self.load_repos()
        self._run(lambda: self.care.set_repo(alias, action), done, f"{action} {alias}…")

    def closeEvent(self, e):
        self._res_timer.stop()
        self._proc_timer.stop()
        super().closeEvent(e)


class _SortItem(QTableWidgetItem):
    sort_value: Any = None

    def __lt__(self, other):
        a, b = getattr(self, "sort_value", None), getattr(other, "sort_value", None)
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


def main():
    import offline_guard
    offline_guard.install()                       # this window never needs the network
    from executor import SystemExecutor
    from core.opensuse_tools import OpenSUSETools
    app = QApplication.instance() or QApplication(sys.argv)
    care = SystemCare(OpenSUSETools(SystemExecutor()))
    care.executor.confirmation_callback = None
    win = SystemCareWindow(care, sys.argv[1] if len(sys.argv) > 1 else "")
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
