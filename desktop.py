# -*- coding: utf-8 -*-
"""
SC 遥测上位机 · 桌面版（Qt 原生窗口，不开浏览器、不起本地服务、不联网）

  * 采集：游戏 gRPC 真数据 / 内置演示假数据，一键切换
  * 配置：口令、gRPC 地址、串口、刷新率、驻留时间全在窗口里填，存 ui_config.json
  * 编排：字段点一下插占位符，页面可增删排序、配切页条件，128x64 实时预览
  * 下发：把当前页文本按 P|... 帧推给 ESP32（固件远程页面模式），改完立刻生效

用法：python desktop.py
"""

import argparse
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import studio  # noqa: E402  复用字段表 / 渲染 / 切页 / 串口 / 配置

from PySide6.QtCore import Qt, QTimer, QSize, Signal  # noqa: E402
from PySide6.QtGui import (QImage, QPainter, QFont, QColor, QPixmap, QIcon,  # noqa: E402
                           QTextOption, QFontMetrics, QPen)
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,  # noqa: E402
                               QHBoxLayout, QGridLayout, QGroupBox, QLabel,
                               QLineEdit, QComboBox, QPushButton, QSpinBox,
                               QListWidget, QTreeWidget, QTreeWidgetItem, QHeaderView,
                               QSizePolicy, QFrame, QMessageBox, QRadioButton,
                               QCheckBox, QStackedWidget)

SCALE = 4
OLED_W, OLED_H = 128, 64


# ------------------------------------------------------------------ 数据仓库（带来源闸门）
class Store2:
    """mock 和 live 都往这里写，靠 allow 决定谁的数据算数"""

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.at = 0.0
        self.count = 0
        self.allow = "mock"

    def put(self, d, src="mock"):
        if src != self.allow:
            return
        with self.lock:
            self.data, self.at = d, time.monotonic()
            self.count += 1

    def get(self):
        with self.lock:
            return self.data, self.at


STORE = Store2()

QSS = """
* { font-family: "Microsoft YaHei UI"; font-size: 12px; }
QMainWindow, QWidget#root { background: #0b0f14; }
QWidget { color: #dbe6f2; }
QGroupBox { border: 1px solid #1f2a37; border-radius: 8px; margin-top: 15px;
            background: #121821; padding: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #7d8ea3; }
QLineEdit, QSpinBox, QComboBox {
    background: #0b1017; border: 1px solid #1f2a37; border-radius: 5px;
    padding: 4px 6px; color: #dbe6f2; selection-background-color: #14413c; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #4fd1c5; }
QPushButton { background: #182231; border: 1px solid #1f2a37; border-radius: 5px;
              padding: 5px 10px; color: #dbe6f2; }
QPushButton:hover { background: #22303f; border-color: #4fd1c5; }
QPushButton:pressed { background: #0f1a24; }
QPushButton:checked { background: #13302c; border-color: #4fd1c5; color: #a7f3ea; }
QPushButton#accent { background: #14413c; border-color: #2f7f76; color: #c8fbf4; }
QPushButton#accent:hover { background: #1b5a53; }
QListWidget, QTreeWidget { background: #0b1017; border: 1px solid #1f2a37; border-radius: 6px;
                           color: #e8f1fb; }
QListWidget::item { padding: 4px 6px; color: #e8f1fb; }
QListWidget::item:hover { background: #16202c; }
QListWidget::item:selected { background: #14413c; color: #ffffff; }
QTreeWidget::item { padding: 3px 2px; color: #e8f1fb; }
QTreeWidget::item:hover { background: #182231; }
QTreeWidget::item:selected { background: #14413c; color: #ffffff; }
/* 下拉框弹出的列表（切页条件用得到）—— 不写这段在深色主题里会是浅底浅字，看不清 */
QComboBox { color: #e8f1fb; }
QComboBox QAbstractItemView { background: #0b1017; color: #e8f1fb; border: 1px solid #2b3b4d;
    selection-background-color: #14413c; selection-color: #ffffff; outline: 0; padding: 2px; }
QComboBox QAbstractItemView::item { min-height: 22px; padding: 2px 8px; }
QMenu { background: #0e141c; color: #e8f1fb; border: 1px solid #2b3b4d; }
QMenu::item { padding: 5px 18px; }
QMenu::item:selected { background: #14413c; color: #ffffff; }
QToolTip { background: #0e141c; color: #e8f1fb; border: 1px solid #2b3b4d; padding: 3px 6px; }
QHeaderView::section { background: #182231; color: #b9c9da; border: 0; padding: 4px; }
QScrollBar:vertical { background: #121821; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #22303f; border-radius: 5px; min-height: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar:horizontal { background: #121821; height: 10px; }
QScrollBar::handle:horizontal { background: #22303f; border-radius: 5px; min-width: 24px; }
QStatusBar { background: #121821; color: #7d8ea3; }
QLabel#title { font-size: 16px; font-weight: 600; letter-spacing: 1px; }
QLabel#badge { border-radius: 9px; padding: 2px 10px; font-weight: 600; }
QLabel#kanban { color: #7d8ea3; }
QLabel#dim { color: #7d8ea3; }
QLabel#warn { color: #ff7b72; }
QLabel#screen { background: #000; border: 1px solid #1f2a37; border-radius: 4px; }
"""


# ------------------------------------------------------------------ 点阵预览
class Screen:
    """把一页画成 128x64 单色点阵：标准版式按真机位置排，自由版式按元素坐标排"""

    def __init__(self):
        self.f_cn = QFont("SimSun")
        self.f_cn.setPixelSize(12)
        self.f_cn.setStyleStrategy(QFont.NoAntialias)
        self.f_big = QFont("Consolas")
        self.f_big.setPixelSize(24)
        self.f_big.setBold(True)
        self.f_big.setStyleStrategy(QFont.NoAntialias)
        self._fcache = {12: self.f_cn, 24: self.f_big}

    # ---- 字体：11/12/16 用宋体点阵（和固件 wqy12 宽度一致），24 用等宽粗体 ----
    def font(self, size):
        px = int(size or 12)
        f = self._fcache.get(px)
        if f is None:
            f = QFont("Consolas" if px >= 24 else "SimSun")
            f.setPixelSize(px)
            f.setBold(px >= 24)
            f.setStyleStrategy(QFont.NoAntialias)
            self._fcache[px] = f
        return f

    def _blank(self):
        img = QImage(OLED_W, OLED_H, QImage.Format_RGB32)
        img.fill(QColor("#000000"))
        return img

    def _painter(self, img):
        p = QPainter(img)
        p.setRenderHint(QPainter.TextAntialiasing, False)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.setPen(QColor("#ffffff"))
        return p

    # ---- 自由版式：一个元素一个元素往上摞 ----
    def draw_els(self, p, els):
        fm = p.fontMetrics()
        for e in els:
            t = e.get("t") or "text"
            x, y = int(e.get("x") or 0), int(e.get("y") or 0)
            if t in ("text", "big"):
                p.setFont(self.font(studio.eff_size(e)))
                s = e.get("s") or ""
                if s:
                    p.drawText(x, y, s)
            elif t == "bar":
                w, h = int(e.get("w") or 60), int(e.get("h") or 8)
                p.setBrush(Qt.NoBrush)
                p.drawRect(x, y, max(1, w - 1), max(1, h - 1))
                val, mx = e.get("val"), float(e.get("max") or 100)
                if val is not None and mx > 0:
                    k = max(0.0, min(1.0, float(val) / mx))
                    iw = int((w - 2) * k)
                    if iw > 0 and h > 2:
                        p.fillRect(x + 1, y + 1, iw, h - 2, QColor("#ffffff"))
                lbl = e.get("label") or ""                 # 只有填了“条标签”才在条边上写字
                if lbl:
                    f = self.font(11)                      # 条边上的标签统一 11 号，跟条高配套
                    fm = QFontMetrics(f)
                    lx = x + w + 2
                    if OLED_W - 1 - lx >= fm.horizontalAdvance(lbl):   # 右边放得下才画
                        p.setFont(f)
                        ly = y + h // 2 + fm.ascent() // 2 - 1         # 竖着跟条对齐
                        p.drawText(lx, ly, lbl)
            elif t == "line":
                p.fillRect(x, y, max(1, int(e.get("w") or OLED_W)), 1, QColor("#ffffff"))
            elif t == "box":
                p.setBrush(Qt.NoBrush)
                p.drawRect(x, y, max(1, int(e.get("w") or 60) - 1), max(1, int(e.get("h") or 12) - 1))
        del fm

    # ---- 自由版式元素的点击范围（OLED 坐标，供预览拖拽命中） ----
    def hits(self, els):
        out = []
        for e in els:
            t = e.get("t") or "text"
            x, y = int(e.get("x") or 0), int(e.get("y") or 0)
            if t in ("text", "big"):
                # y 是文字基线，字形在基线上面，选框要贴着字的墨迹走
                f = self.font(studio.eff_size(e))
                fm = QFontMetrics(f)
                s = e.get("s") or ""
                r = fm.tightBoundingRect(s) if s.strip() else None
                if r is not None and r.width() > 0 and r.height() > 0:
                    out.append((x + r.x(), max(0, y + r.y() - 1),
                                max(4, r.width()), max(6, r.height() + 2)))
                else:
                    asc, desc = fm.ascent(), fm.descent()
                    out.append((x, max(0, y - asc - 1),
                                max(4, fm.horizontalAdvance(s) or 4), asc + desc + 2))
                continue
            if t == "bar":
                w, h = int(e.get("w") or 60), int(e.get("h") or 8)
            elif t == "line":
                w, h = int(e.get("w") or OLED_W), 1
            else:                                   # box
                w, h = int(e.get("w") or 60), int(e.get("h") or 12)
            out.append((x, y, max(1, w), max(1, h)))
        return out

    # ---- 出图 ----
    def image_std(self, txt):
        img = self._blank()
        p = self._painter(img)

        def line(s, base, font=None, clip=None):
            if not s:
                return 0
            if clip:
                p.setClipRect(0, clip[0], OLED_W, clip[1] - clip[0])
            p.setFont(font or self.f_cn)
            p.drawText(0, base, s)
            w = p.fontMetrics().horizontalAdvance(s)
            if clip:
                p.setClipping(False)
            return w

        line(txt.get("title"), 13, clip=(0, 40))
        big = txt.get("big") or ""
        if big:
            p.setClipRect(0, 0, OLED_W, 40)
            p.setFont(self.f_big)
            bw = p.fontMetrics().horizontalAdvance(big)
            p.drawText(0, 36, big)
            if txt.get("unit"):
                p.setFont(self.f_cn)
                p.drawText(bw + 3, 36, txt["unit"])
            p.setClipping(False)
        line(txt.get("l1"), 49, clip=(38, 52))
        line(txt.get("l2"), 62, clip=(52, 64))
        p.end()
        return img

    def image_els(self, els):
        img = self._blank()
        p = self._painter(img)
        self.draw_els(p, els)
        p.end()
        return img

    # ---- 二值化 -> SSD1306 原生显存格式的 1024 字节 ----
    # 屏上显存就是 8 页 × 128 列，每页 8 行压成 1 字节，bit0 = 该页最上面那行，1=亮。
    # 这个格式可以直接 memcpy 进 u8g2 的 buffer，不用再经 drawXBMP 转换（它按 XBM 的
    # LSB 在左来解释数据，MSB 在左的字节喂进去等于每个字节左右镜像，出来就是乱码）。
    def mono(self, img):
        return img.convertToFormat(QImage.Format_Mono, Qt.MonoOnly | Qt.ThresholdDither)

    def raw_bytes(self, img):
        mono = self.mono(img)
        bits = mono.constBits()
        if not isinstance(bits, (bytes, bytearray)):
            bits = bytes(bits)
        out = bytearray(1024)
        for y in range(OLED_H):                     # Qt 的 Mono：0=白 1=黑，16 B/行，MSB 在左
            row = y << 4
            base = (y >> 3) << 7                    # 页基址：page * 128
            mask = 1 << (y & 7)                     # 页内第几行 -> 哪一位
            for xb in range(16):
                v = bits[row + xb]
                if v == 0xFF:                       # 整 8 个像素都是黑，跳过
                    continue
                for k in range(8):
                    if not ((v >> (7 - k)) & 1):    # 0 = 白 = 亮点
                        out[base + (xb << 3) + k] |= mask
        return bytes(out)

    def pixmap(self, img, sel_rect=None):
        mono = self.mono(img)
        out = mono.scaled(OLED_W * SCALE, OLED_H * SCALE, Qt.IgnoreAspectRatio,
                          Qt.FastTransformation)
        if sel_rect:
            pm = QPixmap.fromImage(out)
            q = QPainter(pm)
            pen = QPen(QColor("#33d17a"))
            pen.setWidth(1)
            pen.setStyle(Qt.DashLine)
            q.setPen(pen)
            x, y, w, h = sel_rect
            # 减 1 让虚线和元素边缘重合（drawRect 的 1px 笔正好落在边界像素上）
            q.drawRect(x * SCALE, y * SCALE,
                       max(2, w * SCALE) - 1, max(2, h * SCALE) - 1)
            q.end()
            return pm
        return QPixmap.fromImage(out)


class OledView(QLabel):
    """预览控件：自由版式下可以直接用鼠标拖元素，点一下选中"""

    picked = Signal(int)
    dragged = Signal(int, int, int)

    def __init__(self):
        super().__init__()
        self.setObjectName("screen")
        self.setFixedSize(OLED_W * SCALE + 2, OLED_H * SCALE + 2)
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.PointingHandCursor)
        self._hits = []
        self._drag = None

    def set_hits(self, rects):
        self._hits = rects

    def hit(self, px, py):
        x, y = (px - 1) / SCALE, (py - 1) / SCALE
        for i in range(len(self._hits) - 1, -1, -1):
            rx, ry, rw, rh = self._hits[i]
            if rx - 1 <= x <= rx + rw and ry - 2 <= y <= ry + rh:
                return i
        return -1

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        i = self.hit(ev.position().x(), ev.position().y())
        self.picked.emit(i)
        if i >= 0:
            self._drag = (i, ev.position().x(), ev.position().y(), self._hits[i])

    def mouseMoveEvent(self, ev):
        if not self._drag:
            return
        i, x0, y0, r = self._drag
        dx = int(round((ev.position().x() - x0) / SCALE))
        dy = int(round((ev.position().y() - y0) / SCALE))
        if dx or dy:
            self.dragged.emit(i, r[0] + dx, r[1] + dy)

    def mouseReleaseEvent(self, ev):
        self._drag = None


# ------------------------------------------------------------------ 主窗口
class App(QMainWindow):
    def __init__(self, start_live=False):
        super().__init__()
        self.sel = 0
        self.source = "mock"
        self.live_status = "未连接"
        self.live_thread = None
        self._live_cfg = ("127.0.0.1:2942", "")
        self.serial_on = False
        self.el_sel = -1
        self._el_lock = False
        self._last_edit = None
        self._fkey = None
        self._fdata = b""
        self._vals = {}
        self._preview_key = None
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._flush_save)
        self.screen = Screen()

        studio.STATE = STORE
        studio.load_cfg()
        cfg = studio.CFG
        cfg.setdefault("passphrase", "")
        cfg.setdefault("addr", "127.0.0.1:2942")
        cfg.setdefault("port", "COM3")
        if not cfg.get("passphrase"):
            for d in (studio.APP_DIR, HERE, studio.BUNDLE):
                f = os.path.join(d, "passphrase.txt")
                if os.path.exists(f):
                    try:
                        with open(f, "r", encoding="utf-8-sig") as fp:
                            t = fp.read().strip()
                        if t:
                            cfg["passphrase"] = t
                            break
                    except Exception:      # noqa: BLE001
                        pass

        self.setWindowTitle("SC 遥测上位机 · 桌面版")
        self.resize(1300, 820)
        self.setMinimumSize(1240, 740)
        self._build_ui()
        self.refresh_ports()
        self.refresh_list()
        self.load_form()
        self._start_workers()

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.tick)
        self.tick_timer.start(120)
        if start_live:
            QTimer.singleShot(500, self.do_live)

    # ---------------- UI
    def _build_ui(self):
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(8)
        v.addWidget(self._build_top())

        mid = QHBoxLayout()
        mid.setSpacing(8)
        mid.addWidget(self._build_fields(), 0)
        mid.addWidget(self._build_editor(), 1)
        mid.addWidget(self._build_preview(), 0)
        v.addLayout(mid, 1)

        sb = self.statusBar()
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setObjectName("dim")
        self.lbl_serial = QLabel("")
        self.lbl_serial.setObjectName("dim")
        sb.addWidget(self.lbl_status, 1)
        sb.addPermanentWidget(self.lbl_serial)

        QApplication.instance().focusChanged.connect(self._on_focus_changed)

    def _build_top(self):
        cfg = studio.CFG
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(7)
        box.setStyleSheet("QWidget{background:#121821;border-radius:8px;}")

        r1 = QHBoxLayout()
        t = QLabel("SC 遥测上位机")
        t.setObjectName("title")
        r1.addWidget(t)
        self.badge = QLabel(" 演示数据 ")
        self.badge.setObjectName("badge")
        r1.addSpacing(8)
        r1.addWidget(self.badge)
        self.lbl_age = QLabel("等待数据")
        self.lbl_age.setObjectName("dim")
        r1.addSpacing(12)
        r1.addWidget(self.lbl_age)
        self.lbl_page = QLabel("—")
        self.lbl_page.setObjectName("kanban")
        r1.addSpacing(14)
        r1.addWidget(self.lbl_page)
        r1.addStretch(1)

        r1.addWidget(self._dim("刷新"))
        self.sp_hz = QSpinBox()
        self.sp_hz.setRange(2, 30)
        self.sp_hz.setValue(int(cfg.get("hz", 10)))
        self.sp_hz.setSuffix(" Hz")
        self.sp_hz.setFixedWidth(78)
        self.sp_hz.valueChanged.connect(self.on_rate)
        r1.addWidget(self.sp_hz)
        r1.addSpacing(8)
        r1.addWidget(self._dim("驻留"))
        self.sp_dwell = QSpinBox()
        self.sp_dwell.setRange(0, 10000)
        self.sp_dwell.setSingleStep(100)
        self.sp_dwell.setValue(int(cfg.get("dwell_ms", 1800)))
        self.sp_dwell.setSuffix(" ms")
        self.sp_dwell.setFixedWidth(92)
        self.sp_dwell.valueChanged.connect(self.on_rate)
        r1.addWidget(self.sp_dwell)
        v.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(self._dim("游戏口令"))
        self.e_pw = QLineEdit(cfg.get("passphrase", ""))
        self.e_pw.setEchoMode(QLineEdit.Password)
        self.e_pw.setPlaceholderText("游戏里 Options > Comms, FOIP, VR & Head Tracking 最下面复制")
        self.e_pw.setMinimumWidth(230)
        self.e_pw.editingFinished.connect(self.save_cfg)
        r2.addWidget(self.e_pw, 1)
        self.btn_show = QPushButton("显示")
        self.btn_show.setCheckable(True)
        self.btn_show.setFixedWidth(52)
        self.btn_show.toggled.connect(
            lambda on: self.e_pw.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        r2.addWidget(self.btn_show)
        self.btn_live = QPushButton("连接游戏")
        self.btn_live.setObjectName("accent")
        self.btn_live.clicked.connect(self.do_live)
        r2.addWidget(self.btn_live)
        self.btn_mock = QPushButton("用演示数据")
        self.btn_mock.clicked.connect(self.do_mock)
        r2.addWidget(self.btn_mock)

        r2.addSpacing(10)
        r2.addWidget(self._dim("gRPC"))
        self.e_addr = QLineEdit(cfg.get("addr", "127.0.0.1:2942"))
        self.e_addr.setFixedWidth(140)
        self.e_addr.setPlaceholderText("127.0.0.1:2942")
        self.e_addr.editingFinished.connect(self.save_cfg)
        r2.addWidget(self.e_addr)

        r2.addSpacing(10)
        r2.addWidget(self._dim("串口"))
        self.cb_port = QComboBox()
        self.cb_port.setMinimumWidth(150)
        self.cb_port.currentIndexChanged.connect(self.save_cfg)
        r2.addWidget(self.cb_port)
        b = QPushButton("刷新")
        b.setFixedWidth(52)
        b.clicked.connect(self.refresh_ports)
        r2.addWidget(b)
        self.btn_serial = QPushButton("下发到屏幕")
        self.btn_serial.setCheckable(True)
        self.btn_serial.toggled.connect(self.toggle_serial)
        r2.addWidget(self.btn_serial)
        v.addLayout(r2)
        return box

    def _dim(self, text):
        l = QLabel(text)
        l.setObjectName("dim")
        return l

    def _build_fields(self):
        g = QGroupBox("全部遥测字段 · 点一下插入")
        g.setFixedWidth(240)
        v = QVBoxLayout(g)
        v.setContentsMargins(8, 6, 8, 8)
        self.e_find = QLineEdit()
        self.e_find.setPlaceholderText("搜字段：护盾 / G / 任务 …")
        self.e_find.setClearButtonEnabled(True)
        self.e_find.textChanged.connect(self.filter_fields)
        v.addWidget(self.e_find)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["字段", "值"])
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(8)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(QTreeWidget.SingleSelection)
        self.tree.header().setStretchLastSection(False)
        self.tree.setColumnWidth(0, 148)
        self.tree.setColumnWidth(1, 76)
        # 值那一列长起来就让它横向滚动，不省略、不裁掉
        self.tree.setTextElideMode(Qt.ElideNone)
        self.tree.setWordWrap(False)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Interactive)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Interactive)
        self._val_w = 76
        self.tree.itemClicked.connect(self.on_field_click)
        v.addWidget(self.tree)

        self.field_items = {}
        grp_item = None
        last = None
        for key, label, grp, _fn in studio.FIELDS:
            if grp != last:
                grp_item = QTreeWidgetItem(["▏" + grp, ""])
                grp_item.setFlags(Qt.ItemIsEnabled)
                f = grp_item.font(0)
                f.setBold(True)
                grp_item.setFont(0, f)
                grp_item.setForeground(0, QColor("#4fd1c5"))
                self.tree.addTopLevelItem(grp_item)
                grp_item.setExpanded(True)
                last = grp
            it = QTreeWidgetItem([label, "—"])
            it.setData(0, Qt.UserRole, key)
            it.setForeground(0, QColor("#e8f1fb"))
            it.setForeground(1, QColor("#f0f7ff"))
            grp_item.addChild(it)
            self.field_items[key] = it
        return g

    def filter_fields(self, text):
        t = (text or "").strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            grp = self.tree.topLevelItem(i)
            shown = 0
            for j in range(grp.childCount()):
                ch = grp.child(j)
                key = ch.data(0, Qt.UserRole) or ""
                hit = (not t) or (t in ch.text(0).lower()) or (t in key.lower()) \
                    or (t in grp.text(0).lower())
                ch.setHidden(not hit)
                shown += 1 if hit else 0
            grp.setHidden(shown == 0)
            if t and shown:
                grp.setExpanded(True)

    def _build_editor(self):
        g = QGroupBox("页面编排（从上到下 = 抢占优先级）")
        v = QVBoxLayout(g)
        v.setContentsMargins(8, 6, 8, 8)
        v.setSpacing(6)

        h = QHBoxLayout()
        self.lst = QListWidget()
        self.lst.setMinimumHeight(104)
        self.lst.setTextElideMode(Qt.ElideNone)
        self.lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.lst.currentRowChanged.connect(self.on_select)
        h.addWidget(self.lst, 1)
        vb = QVBoxLayout()
        vb.setSpacing(3)
        for txt, cmd in (("↑", lambda: self.move(-1)), ("↓", lambda: self.move(1)),
                         ("复制", self.dup), ("删除", self.del_page), ("新增", self.add_page)):
            b = QPushButton(txt)
            b.setFixedWidth(56)
            b.clicked.connect(cmd)
            vb.addWidget(b)
        vb.addStretch(1)
        h.addLayout(vb)
        v.addLayout(h)

        hm = QHBoxLayout()
        hm.addWidget(self._dim("版式"))
        self.rb_std = QRadioButton("标准（固件排版）")
        self.rb_free = QRadioButton("自由（自己摆）")
        self.rb_std.setChecked(True)
        self.rb_std.toggled.connect(self.on_mode)
        hm.addWidget(self.rb_std)
        hm.addWidget(self.rb_free)
        hm.addStretch(1)
        v.addLayout(hm)

        # 页名 / 阈值 / 切页条件：两种版式共用
        self.e_name = QLineEdit()
        self.e_name.setMinimumWidth(110)
        self.sp_thr = QSpinBox()
        self.sp_thr.setRange(0, 999)
        self.sp_thr.setFixedWidth(72)
        self.cb_cond = QComboBox()
        self.cb_cond.setMinimumWidth(170)
        self.cb_cond.setMaxVisibleItems(14)     # 条件多了，下拉只露 14 条，其余滚动
        for _k, lab, _need, _fn in studio.CONDS:
            self.cb_cond.addItem(lab)
        self.cb_cond.currentIndexChanged.connect(self.on_edit)
        self.sp_thr.valueChanged.connect(self.on_edit)
        hs = QGridLayout()
        hs.setHorizontalSpacing(8)
        hs.setVerticalSpacing(4)
        hs.setColumnMinimumWidth(0, 56)
        hs.addWidget(self._dim("页名"), 0, 0)
        hs.addWidget(self.e_name, 0, 1)
        hs.addWidget(self._dim("阈值"), 0, 2)
        hs.addWidget(self.sp_thr, 0, 3)
        hs.addWidget(self._dim("切页条件"), 1, 0)
        hs.addWidget(self.cb_cond, 1, 1, 1, 3)
        v.addLayout(hs)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_std_form())
        self.stack.addWidget(self._build_free_form())
        v.addWidget(self.stack, 1)

        for e in (self.e_name, self.e_title, self.e_big, self.e_unit, self.e_l1, self.e_l2):
            e.textEdited.connect(self.on_edit)
        return g

    def _build_std_form(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(5)
        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(5)
        form.setColumnMinimumWidth(0, 56)
        form.setColumnStretch(1, 3)
        form.setColumnStretch(3, 1)

        self.e_title = QLineEdit()
        self.e_title.setMinimumWidth(150)
        self.e_big = QLineEdit()
        self.e_big.setMinimumWidth(90)
        self.e_unit = QLineEdit()
        self.e_unit.setMinimumWidth(66)

        form.addWidget(self._dim("标题"), 0, 0)
        form.addWidget(self.e_title, 0, 1, 1, 3)
        form.addWidget(self._dim("大字"), 1, 0)
        form.addWidget(self.e_big, 1, 1)
        form.addWidget(self._dim("单位"), 1, 2)
        form.addWidget(self.e_unit, 1, 3)

        self.e_l1 = QLineEdit()
        self.e_l2 = QLineEdit()
        form.addWidget(self._dim("第一行"), 2, 0)
        form.addWidget(self.e_l1, 2, 1, 1, 2)
        self.lbl_w1 = self._dim("0/21")
        form.addWidget(self.lbl_w1, 2, 3, Qt.AlignRight)

        form.addWidget(self._dim("第二行"), 3, 0)
        form.addWidget(self.e_l2, 3, 1, 1, 2)
        self.lbl_w2 = self._dim("0/21")
        form.addWidget(self.lbl_w2, 5, 3, Qt.AlignRight)

        v.addLayout(form)

        self.lbl_warn = QLabel("")
        self.lbl_warn.setObjectName("warn")
        v.addWidget(self.lbl_warn)
        hint = QLabel("模板里写 {speed}，渲染时替换成当前值；点左边字段会插到光标处。\n"
                      "标题最多 10 个汉字，信息行最多 21 个半角字符（汉字算 2），超了真机会被裁。\n"
                      "条件按列表顺序判定，先命中先显示；没配条件的页是兜底页。")
        hint.setObjectName("dim")
        hint.setWordWrap(True)
        v.addWidget(hint)
        v.addStretch(1)
        return w

    def _build_free_form(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)

        hb = QHBoxLayout()
        hb.setSpacing(3)
        for t, lab in studio.EL_TYPES:
            b = QPushButton("＋" + lab)
            b.setFixedHeight(24)
            b.clicked.connect(lambda _c=False, t=t: self.el_add(t))
            hb.addWidget(b)
        v.addLayout(hb)

        self.lst_el = QListWidget()
        self.lst_el.setMinimumHeight(88)
        self.lst_el.setTextElideMode(Qt.ElideNone)
        self.lst_el.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.lst_el.currentRowChanged.connect(self.on_el_select)
        v.addWidget(self.lst_el, 1)

        hb2 = QHBoxLayout()
        hb2.setSpacing(3)
        for txt, cmd in (("↑", lambda: self.el_move(-1)), ("↓", lambda: self.el_move(1)),
                         ("复制", self.el_dup), ("删除", self.el_del),
                         ("清空", self.el_clear)):
            b = QPushButton(txt)
            b.setFixedWidth(52)
            b.clicked.connect(cmd)
            hb2.addWidget(b)
        hb2.addStretch(1)
        v.addLayout(hb2)

        form = QGridLayout()
        form.setHorizontalSpacing(6)
        form.setVerticalSpacing(4)
        self.cb_et = QComboBox()
        for t, lab in studio.EL_TYPES:
            self.cb_et.addItem(lab, t)
        self.cb_esz = QComboBox()
        for s in studio.EL_SIZES:
            self.cb_esz.addItem("%d px" % s, s)
        self.sp_x = self._spin(0, 127)
        self.sp_y = self._spin(0, 63)
        self.sp_w = self._spin(1, 128)
        self.sp_h = self._spin(1, 64)
        self.sp_max = self._spin(1, 9999)
        form.addWidget(self._dim("类型"), 0, 0)
        form.addWidget(self.cb_et, 0, 1)
        form.addWidget(self._dim("字号"), 0, 2)
        form.addWidget(self.cb_esz, 0, 3)
        form.addWidget(self._dim("X"), 1, 0)
        form.addWidget(self.sp_x, 1, 1)
        form.addWidget(self._dim("Y"), 1, 2)
        form.addWidget(self.sp_y, 1, 3)
        form.addWidget(self._dim("宽"), 2, 0)
        form.addWidget(self.sp_w, 2, 1)
        form.addWidget(self._dim("高"), 2, 2)
        form.addWidget(self.sp_h, 2, 3)
        v.addLayout(form)

        self.e_es = QLineEdit()
        self.e_es.setPlaceholderText("内容，例如 {speed} km/h 或 护盾{shield}%")
        self.e_ev = QLineEdit()
        self.e_ev.setPlaceholderText("进度条取值，例如 {shield}")
        self.e_elbl = QLineEdit()
        self.e_elbl.setPlaceholderText("进度条右侧文字，例如 {shield}%")
        for lab, e in (("内容", self.e_es), ("条值", self.e_ev), ("条标签", self.e_elbl)):
            r = QHBoxLayout()
            lb = self._dim(lab)
            lb.setFixedWidth(50)
            r.addWidget(lb)
            r.addWidget(e)
            v.addLayout(r)

        for s in (self.sp_x, self.sp_y, self.sp_w, self.sp_h, self.sp_max):
            s.valueChanged.connect(self.on_el_edit)
        self.cb_et.currentIndexChanged.connect(self.on_el_edit)
        self.cb_esz.currentIndexChanged.connect(self.on_el_edit)
        for e in (self.e_es, self.e_ev, self.e_elbl):
            e.textEdited.connect(self.on_el_edit)

        hint = QLabel("Y 是基线上沿（文字底边）。点右边屏幕可以直接选中/拖动元素。\n"
                      "这一页走点阵下发：PC 画好 128×64 位图推给板子，板子只贴图，\n"
                      "所以字号、位置、进度条长度所见即所得。")
        hint.setObjectName("dim")
        hint.setWordWrap(True)
        v.addWidget(hint)
        return w

    def _spin(self, lo, hi):
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setFixedWidth(72)
        s.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        return s

    def _build_preview(self):
        g = QGroupBox("128×64 实时预览（4 倍放大）")
        g.setFixedWidth(540)
        v = QVBoxLayout(g)
        v.setContentsMargins(10, 8, 10, 10)
        v.setSpacing(6)
        self.lbl_screen = OledView()
        self.lbl_screen.picked.connect(self.on_preview_pick)
        self.lbl_screen.dragged.connect(self.on_preview_drag)
        v.addWidget(self.lbl_screen, 0, Qt.AlignHCenter)
        self.lbl_why = QLabel("—")
        self.lbl_why.setObjectName("dim")
        self.lbl_why.setAlignment(Qt.AlignHCenter)
        v.addWidget(self.lbl_why)

        hp = QHBoxLayout()
        self.chk_follow = QCheckBox("预览跟随实际显示")
        self.chk_follow.setToolTip("勾上：预览 = 电视上真在播的那页；不勾：预览 = 左边选中的那页")
        hp.addWidget(self.chk_follow)
        self.chk_pin = QCheckBox("锁屏在这一页")
        self.chk_pin.setToolTip("勾上：不管玩家什么状态，都往板子推选中的这一页（调版式用）")
        hp.addWidget(self.chk_pin)
        hp.addStretch(1)
        v.addLayout(hp)

        box = QFrame()
        gd = QGridLayout(box)
        gd.setContentsMargins(6, 8, 6, 0)
        gd.setHorizontalSpacing(10)
        gd.setVerticalSpacing(3)
        self.kv = {}
        for i, (k, name) in enumerate([("speed", "速度"), ("alt", "高度"),
                                       ("shield", "护盾 / 船体"), ("qt", "量子"),
                                       ("fps", "帧率 / 延迟"), ("hr", "心率")]):
            gd.addWidget(self._dim(name), i, 0)
            val = QLabel("—")
            val.setAlignment(Qt.AlignRight)
            gd.addWidget(val, i, 1)
            self.kv[k] = val
        gd.setColumnStretch(1, 1)
        v.addWidget(box)
        tip = QLabel("这条线 = 真机现在显示的内容。上面改任何一个字都会立刻重绘，\n"
                     "点「下发到屏幕」才开始往板子推（10 帧/秒）。")
        tip.setObjectName("dim")
        v.addWidget(tip)
        v.addStretch(1)
        return g

    # ---------------- 采集线程
    def _start_workers(self):
        threading.Thread(target=studio.mock_worker, daemon=True).start()
        threading.Thread(target=studio.serial_worker, daemon=True).start()

    def do_mock(self):
        STORE.allow = "mock"
        self.source = "mock"
        self.live_status = "演示数据"
        self.badge.setText(" 演示数据 ")
        self.badge.setStyleSheet("background:#1a150f;color:#f0a03c;border:1px solid #4d3a2a;")

    def do_live(self):
        pw = self.e_pw.text().strip()
        if not pw:
            QMessageBox.information(self, "要口令",
                                    "游戏里打开 Options > Comms, FOIP, VR & Head Tracking，\n"
                                    "拉到最下面点 Game Telemetry Passphrase 复制，\n"
                                    "粘到上面的「游戏口令」框里，再点「连接游戏」。")
            self.e_pw.setFocus()
            return
        studio.CFG["passphrase"] = pw
        studio.CFG["addr"] = self.e_addr.text().strip() or "127.0.0.1:2942"
        self.save_cfg()
        self._live_cfg = (studio.CFG["addr"], pw)
        if not (self.live_thread and self.live_thread.is_alive()):
            self.live_thread = threading.Thread(target=self.live_worker, daemon=True)
            self.live_thread.start()
        STORE.allow = "live"
        self.source = "live"
        self.badge.setText(" 游戏数据 ")
        self.badge.setStyleSheet("background:#0f1a15;color:#7ee787;border:1px solid #2a4d3a;")

    def live_worker(self):
        try:
            import grpc
            from sc.game.telemetry.v1 import api_pb2, api_pb2_grpc
        except Exception as e:      # noqa: BLE001
            self.live_status = "采集模块缺失：%s" % e
            return
        while True:
            addr, pw = self._live_cfg
            md = (("authorization", "Bearer %s" % pw),)
            try:
                with grpc.insecure_channel(addr) as ch:
                    self.live_status = "连接 %s …" % addr
                    stub = api_pb2_grpc.GameTelemetryServiceStub(ch)
                    for resp in stub.TelemetryStream(api_pb2.TelemetryStreamRequest(), metadata=md):
                        STORE.put(studio.bridge.extract(resp), "live")
                        self.live_status = "已连接 %s" % addr
            except Exception as e:      # noqa: BLE001
                code = getattr(e, "code", lambda: None)()
                if code == grpc.StatusCode.UNAUTHENTICATED:
                    self.live_status = "口令不对，去游戏里重新复制"
                elif code == grpc.StatusCode.UNAVAILABLE:
                    det = (getattr(e, "details", lambda: "")() or "")
                    self.live_status = ("连不上：游戏没开？" if "refused" in det.lower()
                                        else "遥测服务未就绪")
                else:
                    self.live_status = "出错：%s" % (code or type(e).__name__)
                time.sleep(2.0)

    # ---------------- 串口
    def refresh_ports(self):
        self.cb_port.blockSignals(True)
        self.cb_port.clear()
        try:
            from serial.tools import list_ports
            for p in list_ports.comports():
                self.cb_port.addItem("%s · %s" % (p.device, p.description), p.device)
        except Exception:      # noqa: BLE001
            pass
        if self.cb_port.count() == 0:
            self.cb_port.addItem("（没有串口）", "")
        want = studio.CFG.get("port", "COM3")
        for i in range(self.cb_port.count()):
            if self.cb_port.itemData(i) == want:
                self.cb_port.setCurrentIndex(i)
                break
        self.cb_port.blockSignals(False)

    def toggle_serial(self, on):
        if on:
            port = self.cb_port.currentData() or ""
            if not port:
                QMessageBox.warning(self, "没有串口", "先把板子插好，再点「刷新」。")
                self.btn_serial.setChecked(False)
                return
            studio.SER["port"] = port
            studio.SER["on"] = True
            studio.SER["err"] = ""
            studio.CFG["port"] = port
            self.serial_on = True
            self.btn_serial.setText("停止下发")
            self.save_cfg()
        else:
            studio.SER["on"] = False
            try:
                if studio.SER.get("ser"):
                    studio.SER["ser"].close()
            except Exception:      # noqa: BLE001
                pass
            studio.SER["ser"] = None
            self.serial_on = False
            self.btn_serial.setText("下发到屏幕")

    # ---------------- 配置
    def save_cfg(self):
        cfg = studio.CFG
        cfg["passphrase"] = self.e_pw.text().strip()
        cfg["addr"] = self.e_addr.text().strip() or "127.0.0.1:2942"
        p = self.cb_port.currentData()
        if p:
            cfg["port"] = p
        try:
            studio.save_cfg()
        except Exception as e:      # noqa: BLE001
            self.status("配置存不下来：%s" % e)

    def on_rate(self):
        studio.CFG["hz"] = float(self.sp_hz.value())
        studio.CFG["dwell_ms"] = int(self.sp_dwell.value())
        self._save_timer.start(300)

    def _flush_save(self):
        try:
            studio.save_cfg()
        except Exception:      # noqa: BLE001
            pass

    def status(self, txt):
        self.lbl_status.setText(txt)

    # ---------------- 页面
    def pages(self):
        return studio.CFG["pages"]

    def cur_page(self):
        ps = self.pages()
        return ps[self.sel] if 0 <= self.sel < len(ps) else None

    def refresh_list(self):
        self.lst.blockSignals(True)
        self.lst.clear()
        for i, p in enumerate(self.pages()):
            cond = studio.COND_MAP.get(p.get("cond") or "")
            ctext = cond[0] if cond else "默认"
            thr = ""
            if cond and cond[1]:
                thr = " %g" % float(p.get("thr") or 0)
            self.lst.addItem(" %d. %s      %s%s" % (i + 1, p.get("name") or "页", ctext, thr))
        if 0 <= self.sel < self.lst.count():
            self.lst.setCurrentRow(self.sel)
        self.lst.blockSignals(False)

    def load_form(self):
        p = self.cur_page()
        if not p:
            return
        for e, key in ((self.e_name, "name"), (self.e_title, "title"), (self.e_big, "big"),
                       (self.e_unit, "unit"), (self.e_l1, "l1"), (self.e_l2, "l2")):
            e.blockSignals(True)
            e.setText(p.get(key) or "")
            e.blockSignals(False)
        cond = p.get("cond") or ""
        idx = 0
        for i, (k, _lab, _need, _fn) in enumerate(studio.CONDS):
            if k == cond:
                idx = i
                break
        self.cb_cond.blockSignals(True)
        self.cb_cond.setCurrentIndex(idx)
        self.cb_cond.blockSignals(False)
        self.sp_thr.blockSignals(True)
        self.sp_thr.setValue(int(float(p.get("thr") or 0)))
        self.sp_thr.setEnabled(bool(studio.CONDS[idx][2]))
        self.sp_thr.blockSignals(False)
        free = studio.is_free(p)
        self.rb_std.blockSignals(True)
        self.rb_free.blockSignals(True)
        self.rb_std.setChecked(not free)
        self.rb_free.setChecked(free)
        self.rb_std.blockSignals(False)
        self.rb_free.blockSignals(False)
        self.stack.setCurrentIndex(1 if free else 0)
        if free:
            self.el_refresh(max(0, getattr(self, "el_sel", 0)))
        else:
            self.lst_el.blockSignals(True)
            self.lst_el.clear()
            self.lst_el.blockSignals(False)
            self.el_sel = -1
            self.el_load(None)
        self.update_widths()

    def on_select(self, row):
        if row < 0:
            return
        self.sel = row
        self.load_form()

    def on_edit(self, *_a):
        p = self.cur_page()
        if not p:
            return
        p["name"] = self.e_name.text().strip() or "页"
        p["title"] = self.e_title.text()
        p["big"] = self.e_big.text()
        p["unit"] = self.e_unit.text()
        p["l1"] = self.e_l1.text()
        p["l2"] = self.e_l2.text()
        i = self.cb_cond.currentIndex()
        if 0 <= i < len(studio.CONDS):
            p["cond"] = studio.CONDS[i][0]
            self.sp_thr.setEnabled(bool(studio.CONDS[i][2]))
        p["thr"] = float(self.sp_thr.value())
        self.update_widths()
        self.refresh_list()
        self._preview_key = None
        self._save_timer.start(400)

    # ---------------- 版式：标准 / 自由
    def on_mode(self, std):
        p = self.cur_page()
        if not p:
            return
        if std:
            els = studio.page_els(p)
            if els:
                p["els_bak"] = els
                p["els"] = []
            self.stack.setCurrentIndex(0)
            self.lst_el.blockSignals(True)
            self.lst_el.clear()
            self.lst_el.blockSignals(False)
            self.el_sel = -1
            self.el_load(None)
        else:
            if not studio.page_els(p):
                p["els"] = p.get("els_bak") or studio.els_from_std(p)
            self.stack.setCurrentIndex(1)
            self.el_refresh(0)
        self._preview_key = None
        self._save_timer.start(300)

    def el_list(self):
        p = self.cur_page()
        if p is None:
            return [], []
        if not isinstance(p.get("els"), list):
            p["els"] = []
        return p, p["els"]

    def el_refresh(self, sel=0):
        _p, els = self.el_list()
        self.lst_el.blockSignals(True)
        self.lst_el.clear()
        for i, e in enumerate(els):
            self.lst_el.addItem(self.el_title(i, e))
        self.lst_el.blockSignals(False)
        if els:
            self.lst_el.setCurrentRow(max(0, min(sel, len(els) - 1)))
        else:
            self.el_sel = -1
            self.el_load(None)

    def el_title(self, i, e):
        return " %d  %s  %s  (%d,%d)" % (
            i + 1, studio.EL_TYPE_MAP.get(e.get("t"), e.get("t")),
            (e.get("s") or e.get("v") or "")[:14],
            int(e.get("x") or 0), int(e.get("y") or 0))

    def el_retitle(self, i):
        _p, els = self.el_list()
        if 0 <= i < len(els) and i < self.lst_el.count():
            self.lst_el.blockSignals(True)
            self.lst_el.item(i).setText(self.el_title(i, els[i]))
            self.lst_el.blockSignals(False)

    def el_cur(self):
        _p, els = self.el_list()
        i = getattr(self, "el_sel", -1)
        return els[i] if 0 <= i < len(els) else None

    def on_el_select(self, row):
        self.el_sel = row
        self.el_load(row)

    def el_load(self, row=None):
        if row is None:
            row = getattr(self, "el_sel", -1)
        _p, els = self.el_list()
        e = els[row] if 0 <= row < len(els) else None
        self._el_lock = True
        ws = (self.cb_et, self.cb_esz, self.sp_x, self.sp_y, self.sp_w, self.sp_h,
              self.sp_max, self.e_es, self.e_ev, self.e_elbl)
        for w in ws:
            w.setEnabled(e is not None)
        if e is None:
            for w in (self.e_es, self.e_ev, self.e_elbl):
                w.clear()
        else:
            t = e.get("t") or "text"
            self.cb_et.setCurrentIndex(max(0, self.cb_et.findData(t)))
            self.cb_esz.setCurrentIndex(max(0, self.cb_esz.findData(int(e.get("size") or 12))))
            self.sp_x.setValue(int(e.get("x") or 0))
            self.sp_y.setValue(int(e.get("y") or 0))
            self.sp_w.setValue(int(e.get("w") or 60))
            self.sp_h.setValue(int(e.get("h") or 8))
            self.sp_max.setValue(int(e.get("max") or 100))
            self.e_es.setText(e.get("s") or "")
            self.e_ev.setText(e.get("v") or "")
            self.e_elbl.setText(e.get("label") or "")
            self.e_ev.setEnabled(t == "bar")
            self.e_elbl.setEnabled(t == "bar")
            self.sp_max.setEnabled(t == "bar")
            self.sp_h.setEnabled(t in ("bar", "box"))
            self.sp_w.setEnabled(t in ("bar", "box", "line"))
            self.cb_esz.setEnabled(t in ("text", "big"))
        self._el_lock = False

    def on_el_edit(self, *_a):
        if getattr(self, "_el_lock", False):
            return
        e = self.el_cur()
        if not e:
            return
        t = self.cb_et.currentData() or "text"
        e["t"] = t
        e["x"] = int(self.sp_x.value())
        e["y"] = int(self.sp_y.value())
        e["w"] = int(self.sp_w.value())
        e["h"] = int(self.sp_h.value())
        e["size"] = int(self.cb_esz.currentData() or 12)
        e["s"] = self.e_es.text()
        e["v"] = self.e_ev.text()
        e["label"] = self.e_elbl.text()
        e["max"] = int(self.sp_max.value())
        self.el_retitle(self.el_sel)
        self.el_load(self.el_sel)
        self._preview_key = None
        self._save_timer.start(400)

    def el_add(self, t):
        p, els = self.el_list()
        if p is None:
            return
        y = {"bar": 46, "line": 30, "box": 40}.get(t, 12)
        if els:
            y = min(52, max(y, int(els[-1].get("y") or 0) + 11))
        els.append(studio.new_el(t, 0, y))
        self.el_refresh(len(els) - 1)
        self._preview_key = None
        self._save_timer.start(300)

    def el_del(self):
        _p, els = self.el_list()
        i = getattr(self, "el_sel", -1)
        if 0 <= i < len(els):
            els.pop(i)
            self.el_refresh(max(0, i - 1))
            self._preview_key = None
            self._save_timer.start(300)

    def el_dup(self):
        _p, els = self.el_list()
        i = getattr(self, "el_sel", -1)
        if 0 <= i < len(els):
            e = json.loads(json.dumps(els[i]))
            e["y"] = min(63, int(e.get("y") or 0) + 11)
            els.insert(i + 1, e)
            self.el_refresh(i + 1)
            self._preview_key = None
            self._save_timer.start(300)

    def el_move(self, d):
        _p, els = self.el_list()
        i = getattr(self, "el_sel", -1)
        j = i + d
        if 0 <= i < len(els) and 0 <= j < len(els):
            els[i], els[j] = els[j], els[i]
            self.el_refresh(j)
            self._preview_key = None
            self._save_timer.start(300)

    def el_clear(self):
        p, els = self.el_list()
        if p is None:
            return
        p["els"] = []
        self.el_refresh(0)
        self._preview_key = None
        self._save_timer.start(300)

    def on_preview_pick(self, i):
        if not self.rb_free.isChecked() or i < 0:
            return
        self.el_sel = i
        self.lst_el.blockSignals(True)
        self.lst_el.setCurrentRow(i)
        self.lst_el.blockSignals(False)
        self.el_load(i)

    def on_preview_drag(self, i, x, y):
        _p, els = self.el_list()
        if not (0 <= i < len(els)):
            return
        els[i]["x"] = max(0, min(127, x))
        els[i]["y"] = max(0, min(63, y))
        self._el_lock = True
        self.sp_x.setValue(els[i]["x"])
        self.sp_y.setValue(els[i]["y"])
        self._el_lock = False
        self.el_retitle(i)
        self._preview_key = None
        self._save_timer.start(500)

    def on_field_click(self, item, _col):
        key = item.data(0, Qt.UserRole)
        if not key:
            return
        # 点字段时焦点的输入框已经被树抢走了，只能靠"最后编辑过的那个框"来决定插到哪
        free = self.stack.currentIndex() == 1
        pool = ((self.e_es, self.e_ev, self.e_elbl) if free else
                (self.e_title, self.e_big, self.e_unit, self.e_l1, self.e_l2))
        t = getattr(self, "_last_edit", None)
        if t not in pool or not t.isEnabled():
            t = self.e_es if free else self.e_l1
        t.insert("{%s}" % key)
        t.setFocus()
        if free:
            self.on_el_edit()
        else:
            self.on_edit()

    def _on_focus_changed(self, _old, new):
        """"最后摸过的输入框"：占位符要插回这里"""
        if isinstance(new, QLineEdit):
            pool = (self.e_title, self.e_big, self.e_unit, self.e_l1, self.e_l2,
                    self.e_es, self.e_ev, self.e_elbl)
            if new in pool:
                self._last_edit = new

    def _rebuild(self):
        self.refresh_list()
        self.load_form()
        self._save_timer.start(200)

    def move(self, d):
        ps = self.pages()
        j = self.sel + d
        if 0 <= self.sel < len(ps) and 0 <= j < len(ps):
            ps[self.sel], ps[j] = ps[j], ps[self.sel]
            self.sel = j
            self._rebuild()

    def dup(self):
        ps = self.pages()
        if 0 <= self.sel < len(ps):
            ps.insert(self.sel + 1, json.loads(json.dumps(ps[self.sel])))
            self.sel += 1
            self._rebuild()

    def del_page(self):
        ps = self.pages()
        if len(ps) <= 1:
            return
        ps.pop(self.sel)
        self.sel = max(0, self.sel - 1)
        self._rebuild()

    def add_page(self):
        ps = self.pages()
        ps.append({"name": "新页", "title": "新页", "big": "{speed}", "unit": "km/h",
                   "l1": "", "l2": "", "cond": "", "thr": 0})
        self.sel = len(ps) - 1
        self._rebuild()

    # ---------------- 宽度提示
    def _w(self, s):
        vals = self._vals or {}

        def sub(m):
            v = vals.get(m.group(1))
            return str(v) if v is not None else m.group(0)
        out = re.sub(r"\{([a-z_]+)\}", sub, s or "")
        return sum(2 if ord(ch) > 0x2E7F else 1 for ch in out)

    def update_widths(self):
        for lbl, e, lim in ((self.lbl_w1, self.e_l1, 21), (self.lbl_w2, self.e_l2, 21)):
            n = self._w(e.text())
            lbl.setText("%d/%d" % (n, lim))
            lbl.setStyleSheet("color:%s;" % ("#ff7b72" if n > lim else "#7d8ea3"))
        warns = []
        if self._w(self.e_l1.text()) > 21:
            warns.append("第一行超出屏宽，真机会被裁掉")
        if self._w(self.e_l2.text()) > 21:
            warns.append("第二行超出屏宽，真机会被裁掉")
        self.lbl_warn.setText("　".join(warns))

    # ---------------- 主循环
    def paint(self, page, d, stale):
        """出一张 128x64 图和要下发的帧：标准页发文本帧，自由页发点阵帧"""
        if studio.is_free(page):
            els = studio.render_els(page, d, stale)
            img = self.screen.image_els(els)
            return img, els, None
        txt = studio.render_page(page, d, stale)
        return self.screen.image_std(txt), None, txt

    def tick(self):
        d, at = STORE.get()
        age = int((time.monotonic() - at) * 1000) if at else 0
        stale = d is None or age > 2000
        pages = self.pages()
        idx = studio.tick_page(d, stale)
        live_page = pages[idx] if 0 <= idx < len(pages) else (pages[0] if pages else {})
        edit_page = pages[self.sel] if 0 <= self.sel < len(pages) else live_page
        follow = self.chk_follow.isChecked()
        show = live_page if follow else edit_page

        # ---- 预览：默认就画"列表里选中的那页"，勾了跟随才画实际在播的
        edit_view = self.rb_free.isChecked() and not follow and studio.is_free(show)
        img, els, txt = self.paint(show, d, stale)
        key = (json.dumps(els if els is not None else txt, ensure_ascii=False, sort_keys=True),
               stale, edit_view, getattr(self, "el_sel", -1) if edit_view else -1)
        if key != self._preview_key:
            self._preview_key = key
            rect = None
            if edit_view:
                hits = self.screen.hits(els or [])
                self.lbl_screen.set_hits(hits)
                if 0 <= self.el_sel < len(hits):
                    rect = hits[self.el_sel]
            else:
                self.lbl_screen.set_hits([])
            self.lbl_screen.setPixmap(self.screen.pixmap(img, rect))

        # ---- 下发：锁屏就推选中的这页，否则推状态机判出来的那页
        send_page = edit_page if self.chk_pin.isChecked() else live_page
        try:
            if studio.is_free(send_page):
                sels = studio.render_els(send_page, d, stale)
                fps_key = ("bmp", json.dumps(sels, ensure_ascii=False, sort_keys=True))
                if fps_key != self._fkey:
                    self._fkey = fps_key
                    self._fdata = studio.frame_bmp(
                        self.screen.raw_bytes(self.screen.image_els(sels)))
                studio.SER["frame"] = self._fdata
            else:
                stxt = studio.render_page(send_page, d, stale)
                fps_key = ("txt", json.dumps(stxt, ensure_ascii=False, sort_keys=True))
                if fps_key != self._fkey:
                    self._fkey = fps_key
                    self._fdata = studio.frame_text(stxt)
                studio.SER["frame"] = self._fdata
            studio.SER["frame_at"] = time.monotonic()
        except Exception as ex:      # noqa: BLE001  渲染失败不能把界面拖死
            studio.SER["err"] = "帧生成失败：%s" % ex

        self.lbl_age.setText("无数据" if stale else "数据 %d ms 前" % age)
        self.lbl_page.setText("第 %d/%d 页 · %s · %s" % (
            idx + 1, len(pages), live_page.get("name") or "", studio.PG.get("why") or ""))
        self.lbl_why.setText("预览：第 %d 页 %s%s" % (
            (idx + 1) if follow else (self.sel + 1),
            (live_page if follow else edit_page).get("name") or "",
            "" if follow else "（编辑中）"))

        vals = studio.values(d)
        self._vals = vals
        fvals = studio.values(d, full=True)      # 字段列表要全文，屏上仍用截断版
        fm = self.tree.fontMetrics()
        wmax = 0
        for k, it in self.field_items.items():
            val = fvals.get(k, "—")
            if it.text(1) != val:
                it.setText(1, val)
                it.setToolTip(1, "" if len(str(val)) < 9 else "%s：%s" % (it.text(0), val))
            if len(val) > 3:                       # 粗略筛一下，省点计算
                wmax = max(wmax, fm.horizontalAdvance(val))
        # 值那一列跟着最长的一条值变宽：放不下就出横向滚动条，不再把字截掉
        w = max(76, min(700, wmax + 18))
        if abs(w - self._val_w) > 2:
            self._val_w = w
            self.tree.setColumnWidth(1, w)
        self.kv["speed"].setText("%s km/h" % vals.get("speed", "—"))
        self.kv["alt"].setText("%s m" % vals.get("alt", "—"))
        self.kv["shield"].setText("%s%% / %s%%" % (vals.get("shield", "—"), vals.get("hull", "—")))
        self.kv["qt"].setText("%s · %s%%" % (vals.get("qt", "—"), vals.get("qt_spool", "—")))
        self.kv["fps"].setText("%s / %s ms" % (vals.get("fps", "—"), vals.get("ping", "—")))
        self.kv["hr"].setText(vals.get("hr", "—"))
        self.update_widths()

        if self.source == "live":
            self.lbl_status.setText("采集：%s" % self.live_status)
        else:
            self.lbl_status.setText("采集：演示数据（60 秒演一轮：巡航→量子→挨打→掉帧→着陆）")
        if self.serial_on:
            back = ""
            if studio.SER.get("bmp_ok") or studio.SER.get("bmp_bad"):
                back = " · 板子收下 %d 帧" % studio.SER["bmp_ok"]
                if studio.SER.get("bmp_bad"):
                    back += "（%d 帧校验失败）" % studio.SER["bmp_bad"]
            self.lbl_serial.setText("%s 下发中 · 已发 %d 帧%s" % (
                studio.SER["port"], studio.SER["sent"], back))
        elif studio.SER.get("err"):
            self.lbl_serial.setText(studio.SER["err"])
        else:
            self.lbl_serial.setText("")

    def closeEvent(self, ev):
        try:
            studio.SER["on"] = False
            if studio.SER.get("ser"):
                studio.SER["ser"].close()
        except Exception:      # noqa: BLE001
            pass
        try:
            self.save_cfg()
        except Exception:      # noqa: BLE001
            pass
        super().closeEvent(ev)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="强制用演示数据启动")
    ap.add_argument("--live", action="store_true", help="启动就尝试连游戏")
    a, _ = ap.parse_known_args()

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    app.setApplicationName("SC 遥测上位机")
    ico = os.path.join(studio.BUNDLE, "icon256.png")
    if os.path.exists(ico):
        app.setWindowIcon(QIcon(ico))

    w = App(start_live=(a.live and not a.mock))
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main() or 0)
