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
import copy
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import studio  # noqa: E402  复用字段表 / 渲染 / 切页 / 串口 / 配置
import bridge  # noqa: E402  gRPC 采集 + 回传动作（TriggerGameAction）
import sc_actions  # noqa: E402  SDK 字段表里的官方动作 id（游戏没连上时的底表）
import webserve  # noqa: E402  给手机 / 平板浏览器看的座舱页（后台 HTTP）

from PySide6.QtCore import Qt, QTimer, QSize, Signal  # noqa: E402
from PySide6.QtGui import (QImage, QPainter, QFont, QColor, QPixmap, QIcon,  # noqa: E402
                           QTextOption, QFontMetrics, QPen)
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,  # noqa: E402
                               QHBoxLayout, QGridLayout, QGroupBox, QLabel,
                               QLineEdit, QComboBox, QPushButton, QSpinBox,
                               QListWidget, QTreeWidget, QTreeWidgetItem, QHeaderView,
                               QSizePolicy, QFrame, QMessageBox, QRadioButton,
                               QCheckBox, QStackedWidget, QTabWidget, QListWidgetItem,
                               QScrollArea)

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
/* 中间那两个页签（页面编排 / 网页端）：跟着深色主题走 */
QTabWidget { background: #0b0f14; }
/* 页签和内容连成一块：pane 上边线压在页签底边上，选中的页签底色 = pane 底色 */
QTabWidget::pane { border: 1px solid #1f2a37; border-radius: 0 6px 6px 6px;
    background: #0b0f14; top: -1px; }
QTabBar { background: #0b0f14; }
QTabBar::tab { background: #10161f; color: #8fa3b8; border: 1px solid #1f2a37;
    border-bottom: 0; padding: 6px 16px; margin-right: 3px; margin-bottom: 0;
    border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:selected { background: #0b0f14; color: #7ee7d6; border-color: #2f7f76;
    border-bottom-color: #0b0f14; }
QTabBar::tab:hover { color: #dbe6f2; }
/* 滚动区域（网页端那栏套了 QScrollArea）：不写这段会露出系统浅色底，看着像一圈白边 */
QScrollArea { background: #0b0f14; border: 0; }
QScrollArea > QWidget > QWidget { background: #0b0f14; }
QScrollArea > QWidget > QScrollBar { background: #121821; }
QAbstractScrollArea::corner { background: #0b0f14; }
QTreeWidget::branch { background: transparent; }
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


# ------------------------------------------------------------------ 动作分类
# 动作 id / 中文名里命中哪组关键词就算哪组（顺序 = 匹配优先级，别把 flight 放 light 后面）
ACT_GROUPS = [
    ("起落架 / 变形", ("landing", "gear", "transform")),
    ("飞行 / 推进", ("vtol", "thruster", "boost", "decouple", "cruise",
                    "throttle_swap", "speed_limiter", "master_mode", "flightready",
                    "flight", "spool")),
    ("飞行辅助 IFCS", ("ifcs",)),
    ("电力 / 护盾", ("power", "shield")),
    ("武器", ("weapon", "guns", "gun_", "missile", "fire", "pip", "ammo", "turret")),
    ("灯光", ("lights", "light_", "lamp")),
    ("舱门", ("door",)),
    ("量子", ("qdrive", "quantum", "qt_")),
    ("扫描 / 通信 / HUD", ("ping", "scan", "atc", "docking", "hail", "comm",
                          "hud", "ui_scale", "target")),
]


def act_group(nm, label=""):
    """动作归到哪个分类：按 id + 中文名一起匹配，匹配不到的进「其它」"""
    s = (str(nm or "") + " " + str(label or "")).lower()
    for gname, keys in ACT_GROUPS:
        for k in keys:
            if k in s:
                return gname
    return "其它"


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
        # 12 像素中文：字身正好 12 高（ascent=12, descent=0），裁剪框要按基线往上让够 12 行，
        # 否则行1顶掉 1 行、行2顶掉 2 行，看着像两层字糊在一起
        line(txt.get("l1"), 49, clip=(37, 50))
        line(txt.get("l2"), 62, clip=(50, 64))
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

    def pixmap(self, img, sel_rect=None, k=1.0):
        # k = 控件的 devicePixelRatio：高分屏（Windows 150%/200%）下整窗按 1.5 倍绘制，
        # 如果还按 4 倍出图，Qt 会把这 512x256 的位图平滑放大，1 位点阵就被糊成一团。
        # 所以按 4*k 整数倍出图、再把 devicePixelRatio 设成 k，逻辑尺寸仍然 512x256，屏上是逐点对齐的。
        n = max(1, int(round(SCALE * float(k or 1.0))))
        mono = self.mono(img)
        out = mono.scaled(OLED_W * n, OLED_H * n, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        if sel_rect:
            pm = QPixmap.fromImage(out)
            q = QPainter(pm)
            pen = QPen(QColor("#33d17a"))
            pen.setWidth(1)
            pen.setStyle(Qt.DashLine)
            q.setPen(pen)
            x, y, w, h = sel_rect
            # 减 1 让虚线和元素边缘重合（drawRect 的 1px 笔正好落在边界像素上）
            q.drawRect(x * n, y * n, max(2, w * n) - 1, max(2, h * n) - 1)
            q.end()
        else:
            pm = QPixmap.fromImage(out)
        if n != SCALE:
            pm.setDevicePixelRatio(float(n) / SCALE)
        return pm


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
        self._pend = {}            # 动作名 -> {"want": 目标灯, "t": 发出时间}，机械动作期间灯闪
        self._preview_key = None
        self.web_srv = None            # 网页端服务，点了「网页端」才起
        self.web_port = 8021
        self._web_state = {"ok": 0}
        self._web_frame = {"h": ""}
        self._web_t = 0.0
        self._actions = {"ok": False, "err": "", "actions": []}   # 游戏能触发的动作缓存
        self._actions_at = 0.0
        self._actions_busy = False
        self._act_res = {"ok": 1, "msg": ""}                      # 上一次动作的回执
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._flush_save)
        self._web_tab_at = -1.0
        self.wsel = 0                  # 网页页里正在编辑第几页（和 ESP 的 self.sel 无关）
        self._wp_idx = 0               # 平板现在显示第几页（按网页自己的条件算）
        self._wp_why = ""
        self.screen = Screen()

        studio.STATE = STORE
        studio.load_cfg()
        cfg = studio.CFG
        cfg.setdefault("passphrase", "")
        cfg.setdefault("addr", "127.0.0.1:2942")
        cfg.setdefault("port", "COM3")
        self.web_port = int(cfg.get("web_port") or 8021)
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
        self.resize(1380, 820)
        self.setMinimumSize(1240, 740)
        self._build_ui()
        self.refresh_ports()
        self.refresh_list()
        self.load_form()
        self.web_tab_refresh()
        self._start_workers()

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.tick)
        self.tick_timer.start(120)
        if start_live:
            if (studio.CFG.get("passphrase") or "").strip():
                QTimer.singleShot(500, lambda: self.do_live(auto=True))
            else:
                self.live_status = "没有口令，先用演示数据"
                self.badge.setText(" 演示数据 ") 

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
        mid.addWidget(self._build_left(), 0)
        mid.addWidget(self._build_center(), 1)
        v.addLayout(mid, 1)

        sb = self.statusBar()
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setObjectName("dim")
        self.lbl_serial = QLabel("")
        self.lbl_serial.setObjectName("dim")
        sb.addWidget(self.lbl_status, 1)
        sb.addPermanentWidget(self.lbl_serial)

        QApplication.instance().focusChanged.connect(self._on_focus_changed)

    def _build_left(self):
        """左栏：全部字段 + 常看数值"""
        w = QWidget()
        w.setFixedWidth(252)
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(self._build_fields(), 1)
        g = QGroupBox("常看数值")
        gd = QGridLayout(g)
        gd.setContentsMargins(8, 6, 8, 8)
        gd.setHorizontalSpacing(6)
        gd.setVerticalSpacing(3)
        gd.setColumnMinimumWidth(0, 74)
        gd.setColumnMinimumWidth(1, 128)
        self.kv = {}
        for i, (k, name) in enumerate([("speed", "速度"), ("alt", "高度"),
                                       ("shield", "护盾 / 船体"), ("qt", "量子"),
                                       ("fps", "帧率 / 延迟"), ("hr", "心率")]):
            lb = self._dim(name)
            lb.setFixedWidth(74)
            gd.addWidget(lb, i, 0)
            val = QLabel("—")
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            val.setMinimumWidth(122)
            gd.addWidget(val, i, 1)
            self.kv[k] = val
        gd.setColumnStretch(1, 1)
        v.addWidget(g, 0)
        return w

    def _build_center(self):
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_editor(), "页面编排")
        sa = QScrollArea()                       # 网页页那栏内容多，套一层滚动条
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sa.setWidget(self._build_web())
        self.tabs.addTab(sa, "移动端网页")
        self.tabs.currentChanged.connect(self.on_tab)
        return self.tabs

    def on_tab(self, i):
        if i == 1:
            self.web_tab_refresh()

    # ---------------- 移动端网页编排
    def _build_web(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(6)

        col = QHBoxLayout()
        col.setSpacing(8)
        va = QVBoxLayout()          # 左：网页页 + 动作按钮
        va.setSpacing(6)
        vb = QVBoxLayout()          # 右：卡片字段（已选 + 分类树）
        vb.setSpacing(6)

        # ---- 网页自己的页（和 ESP 屏幕那套页完全分开）
        g0 = QGroupBox("网页页")
        g0.setToolTip("平板自己的一套页，和 ESP 屏幕的页无关")
        v0 = QVBoxLayout(g0)
        v0.setContentsMargins(8, 6, 8, 8)
        v0.setSpacing(5)
        h0 = QHBoxLayout()
        self.wlst = QListWidget()
        self.wlst.setMinimumHeight(96)
        self.wlst.setMaximumHeight(96)
        self.wlst.setMinimumWidth(250)
        self.wlst.setTextElideMode(Qt.ElideRight)
        self.wlst.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.wlst.currentRowChanged.connect(self.on_web_page_select)
        h0.addWidget(self.wlst, 1)
        wb = QVBoxLayout()
        wb.setSpacing(3)
        for txt, cmd, tip in (("↑", lambda: self.web_page_move(-1), "往上挪 = 优先级更高"),
                              ("↓", lambda: self.web_page_move(1), "往下挪 = 优先级更低"),
                              ("复制", self.web_page_dup, "连这页的卡片和按钮一起拷一份"),
                              ("删除", self.web_page_del, "删掉这页（至少留一页）"),
                              ("新增", self.web_page_new, "加一页空白网页页")):
            b = QPushButton(txt)
            b.setFixedWidth(52)
            b.setToolTip(tip)
            b.clicked.connect(cmd)
            wb.addWidget(b)
        wb.addStretch(1)
        h0.addLayout(wb)
        rv = QVBoxLayout()        # 右边一列：页名/阈值/条件 + 锁页 + 端口
        rv.setSpacing(4)

        self.e_wname = QLineEdit()
        self.e_wname.setMaximumWidth(110)
        self.cb_wcond = QComboBox()
        self.cb_wcond.setMinimumWidth(110)
        self.cb_wcond.setMaxVisibleItems(14)
        for _k, lab, _need, _fn in studio.CONDS:
            self.cb_wcond.addItem(lab)
        self.cb_wcond.currentIndexChanged.connect(self.on_web_page_edit)
        self.sp_wthr = QSpinBox()
        self.sp_wthr.setRange(0, 999)
        self.sp_wthr.setFixedWidth(72)
        self.sp_wthr.valueChanged.connect(self.on_web_page_edit)
        self.e_wname.textEdited.connect(self.on_web_page_edit)
        ws = QGridLayout()
        ws.setHorizontalSpacing(8)
        ws.setVerticalSpacing(4)
        ws.addWidget(self._dim("页名"), 0, 0)
        ws.addWidget(self.e_wname, 0, 1)
        ws.addWidget(self._dim("阈值"), 0, 2)
        ws.addWidget(self.sp_wthr, 0, 3)
        ws.addWidget(self._dim("切页条件"), 1, 0)
        ws.addWidget(self.cb_wcond, 1, 1, 1, 3)
        ws.setColumnStretch(3, 1)
        rv.addLayout(ws)
        self.lbl_wlive = QLabel("")
        self.lbl_wlive.setObjectName("dim")
        self.lbl_wlive.setWordWrap(True)
        rv.addWidget(self.lbl_wlive)
        hp = QHBoxLayout()
        hp.addWidget(self._dim("平板锁页"))
        b = QPushButton("上屏这页")
        b.setToolTip("让平板固定显示上面选中的这页（不按条件跳）")
        b.clicked.connect(self.web_pin_this)
        hp.addWidget(b)
        b = QPushButton("自动")
        b.clicked.connect(self.web_unpin)
        hp.addWidget(b)
        self.lbl_wpin = QLabel("自动：按条件跳页")
        self.lbl_wpin.setObjectName("dim")
        self.lbl_wpin.setWordWrap(True)
        hp.addWidget(self.lbl_wpin, 1)
        rv.addLayout(hp)
        h0.addLayout(rv, 1)
        v0.addLayout(h0)
        va.addWidget(g0, 0)

        # ---- 显示字段
        g1 = QGroupBox("卡片字段 · 最多 8 个（只改选中的那页）")
        v1 = QVBoxLayout(g1)
        v1.setContentsMargins(8, 6, 8, 8)
        v1.setSpacing(4)
        self.lbl_show = QLabel("已选 0 / 8")
        self.lbl_show.setObjectName("kanban")
        hf = QHBoxLayout()
        hf.addWidget(self.lbl_show)
        hf.addStretch(1)
        for txt, cmd in (("↑", lambda: self.web_show_move(-1)),
                         ("↓", lambda: self.web_show_move(1))):
            b = QPushButton(txt)
            b.setFixedWidth(40)
            b.setToolTip("调这张卡片在平板上的位置（↑ 往前挪）")
            b.clicked.connect(cmd)
            hf.addWidget(b)
        v1.addLayout(hf)
        self.e_find2 = QLineEdit()
        self.e_find2.setPlaceholderText("搜字段：护盾 / 燃料 / 灯 …")
        self.e_find2.setClearButtonEnabled(True)
        self.e_find2.textChanged.connect(self.filter_web_show)
        v1.addWidget(self.e_find2)
        v1.addWidget(self._dim("已选（顺序 = 平板上卡片的顺序，取消勾选就去掉）"))
        self.lst_show = QListWidget()
        self.lst_show.setMinimumHeight(120)
        self.lst_show.setMaximumHeight(200)
        self.lst_show.setTextElideMode(Qt.ElideNone)
        self.lst_show.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.lst_show.itemChanged.connect(self.on_web_show_item)
        v1.addWidget(self.lst_show)
        v1.addWidget(self._dim("全部 %d 个字段（点分类标题展开 / 收起，勾上就加到这一页）" % len(studio.FIELDS)))
        self.tree_pick = QTreeWidget()
        self.tree_pick.setColumnCount(1)
        self.tree_pick.setHeaderHidden(True)
        self.tree_pick.setRootIsDecorated(True)
        self.tree_pick.setIndentation(12)
        self.tree_pick.setMinimumHeight(200)
        self.tree_pick.setTextElideMode(Qt.ElideNone)
        self.tree_pick.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tree_pick.itemChanged.connect(self.on_pick_item)
        self.tree_pick.itemClicked.connect(self.on_pick_click)
        self.tree_pick.itemExpanded.connect(lambda it: self._pick_glyph(it, True))
        self.tree_pick.itemCollapsed.connect(lambda it: self._pick_glyph(it, False))
        v1.addWidget(self.tree_pick, 1)
        vb.addWidget(g1, 1)

        # ---- 动作按钮
        g2 = QGroupBox("动作按钮 · 最多 12 个（只改选中的那页）")
        v2 = QVBoxLayout(g2)
        v2.setContentsMargins(8, 6, 8, 8)
        v2.setSpacing(4)
        hb = QHBoxLayout()
        self.lbl_btn = QLabel("已选 0 / 12")
        self.lbl_btn.setObjectName("kanban")
        hb.addWidget(self.lbl_btn)
        hb.addStretch(1)
        for txt, cmd in (("↑", lambda: self.web_btn_move(-1)),
                         ("↓", lambda: self.web_btn_move(1))):
            b = QPushButton(txt)
            b.setFixedWidth(40)
            b.clicked.connect(cmd)
            hb.addWidget(b)
        b = QPushButton("到游戏里重新拉清单")
        b.clicked.connect(lambda: self.actions_refresh(force=True))
        hb.addWidget(b)
        v2.addLayout(hb)
        self.e_find3 = QLineEdit()
        self.e_find3.setPlaceholderText("搜动作：灯光 / 起落架 / 电源 …（绿色=已选）")
        self.e_find3.setClearButtonEnabled(True)
        self.e_find3.textChanged.connect(self.filter_web_btn)
        v2.addWidget(self.e_find3)
        v2.addWidget(self._dim("已选（顺序 = 平板上的排列，取消勾选就去掉）"))
        self.lst_btn = QListWidget()
        self.lst_btn.setMinimumHeight(84)
        self.lst_btn.setMaximumHeight(120)
        self.lst_btn.setTextElideMode(Qt.ElideNone)
        self.lst_btn.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.lst_btn.itemChanged.connect(self.on_web_btn_item)
        v2.addWidget(self.lst_btn)
        v2.addWidget(self._dim("全部动作（点分类标题展开 / 收起，勾上就加到这一页）"))
        self.tree_btn = QTreeWidget()
        self.tree_btn.setColumnCount(1)
        self.tree_btn.setHeaderHidden(True)
        self.tree_btn.setRootIsDecorated(True)
        self.tree_btn.setIndentation(12)
        self.tree_btn.setMinimumHeight(120)
        self.tree_btn.setTextElideMode(Qt.ElideNone)
        self.tree_btn.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tree_btn.itemChanged.connect(self.on_btn_pick_item)
        self.tree_btn.itemClicked.connect(self.on_btn_pick_click)
        self.tree_btn.itemExpanded.connect(lambda it: self._btn_glyph(it, True))
        self.tree_btn.itemCollapsed.connect(lambda it: self._btn_glyph(it, False))
        v2.addWidget(self.tree_btn, 1)
        va.addWidget(g2, 1)
        col.addLayout(va, 1)
        col.addLayout(vb, 1)
        v.addLayout(col, 1)

        hw = QHBoxLayout()
        hw.addWidget(self._dim("网页端口"))
        self.sp_wport = QSpinBox()
        self.sp_wport.setRange(1024, 65535)
        self.sp_wport.setValue(int(studio.CFG.get("web_port") or 8021))
        self.sp_wport.setFixedWidth(96)
        self.sp_wport.setToolTip("改完要重新点一次右上角「网页端」才生效")
        hw.addWidget(self.sp_wport)
        self.lbl_wurl = QLabel("")
        self.lbl_wurl.setStyleSheet("color:#4fd1c5")
        self.lbl_wurl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        hw.addWidget(self.lbl_wurl, 1)
        rv.addLayout(hw)          # 端口和地址并进「网页页」分组，别在底下再占一行
        return w

    def web_page_label(self, i, p):
        ent = studio.COND_MAP.get(p.get("cond") or "")
        if ent:
            ct = ent[0].replace("（兜底页）", "") or "兜底"
            if ent[1]:
                ct = "%s %g" % (ct, float(p.get("thr") or 0))
        else:
            ct = "兜底"
        mark = "   ◀ 平板显示中" if i == getattr(self, "_wp_idx", 0) else ""
        return " %d. %s   · %s%s" % (i + 1, p.get("name") or "网页", ct, mark)

    def web_tab_refresh(self):
        """刷新「网页端」页签：网页页列表 + 选中那页的页名/条件 + 这页的卡片和按钮"""
        wc = self.web_conf()
        pgs = wc.get("pages") or []
        if not pgs:
            return
        self.wsel = max(0, min(int(getattr(self, "wsel", 0)), len(pgs) - 1))
        live_i = int(getattr(self, "_wp_idx", 0))
        live_why = str(getattr(self, "_wp_why", "") or "")

        self.wlst.blockSignals(True)
        self.wlst.clear()
        for i, p in enumerate(pgs):
            it = QListWidgetItem(self.web_page_label(i, p))
            if i == live_i:
                it.setForeground(QColor("#ffc95b"))
            self.wlst.addItem(it)
        self.wlst.setCurrentRow(self.wsel)
        self.wlst.blockSignals(False)

        p = pgs[self.wsel]
        self.e_wname.blockSignals(True)
        self.e_wname.setText(p.get("name") or "")
        self.e_wname.blockSignals(False)
        ent = studio.COND_MAP.get(p.get("cond") or "")
        ci = 0
        for i, (k, _l, _n, _f) in enumerate(studio.CONDS):
            if k == (p.get("cond") or ""):
                ci = i
                break
        self.cb_wcond.blockSignals(True)
        self.cb_wcond.setCurrentIndex(ci)
        self.cb_wcond.blockSignals(False)
        self.sp_wthr.blockSignals(True)
        self.sp_wthr.setValue(int(float(p.get("thr") or 0)))
        self.sp_wthr.setEnabled(bool(ent and ent[1]))
        self.sp_wthr.blockSignals(False)
        self.lbl_wlive.setText(
            "平板现在：第 %d/%d 页「%s」%s" % (
                live_i + 1, len(pgs), pgs[live_i].get("name") or "网页",
                (" · %s" % live_why) if live_why else ""))
        wpin = self.web_pin_index()
        if 0 <= wpin < len(pgs):
            self.lbl_wpin.setText("锁页中")
        else:
            self.lbl_wpin.setText("自动：按条件跳")

        show = list(p.get("show") or [])
        btns = [b.get("n") for b in (p.get("btns") or [])]
        self.lbl_show.setText("已选 %d / 8%s" % (len(show), "（满了，想换先取消一个）" if len(show) >= 8 else ""))
        self.lbl_btn.setText("已选 %d / 12%s" % (len(btns), "（满了，想换先取消一个）" if len(btns) >= 12 else ""))

        self.lst_show.blockSignals(True)
        self.lst_show.clear()
        fmap = dict((k, (lab, grp)) for k, lab, grp, _fn in studio.FIELDS)
        for i, key in enumerate(show):      # 只放已选的，顺序 = 平板卡片顺序
            lab, grp = fmap.get(key, (key, ""))
            it = QListWidgetItem("%d. %s  ·  %s" % (i + 1, lab, grp))
            it.setData(Qt.UserRole, key)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            it.setForeground(QColor("#00eebc"))
            self.lst_show.addItem(it)
        self.lst_show.blockSignals(False)
        self.fill_pick(show)

        self.lst_btn.blockSignals(True)
        self.lst_btn.clear()
        for i, nm in enumerate(btns):        # 只放已选的，顺序 = 平板按钮顺序
            lab = sc_actions.label_of(nm)
            it = QListWidgetItem("%d. %s   (%s)" % (i + 1, lab, nm))
            it.setData(Qt.UserRole, nm)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            it.setForeground(QColor("#00eebc"))
            self.lst_btn.addItem(it)
        self.lst_btn.blockSignals(False)
        self.fill_btn_pick(btns)
        # 没选中行时默认选第一行，这样直接点 ↑ / ↓ 也有东西可挪
        if self.lst_show.count() and self.lst_show.currentRow() < 0:
            self.lst_show.setCurrentRow(0)
        if self.lst_btn.count() and self.lst_btn.currentRow() < 0:
            self.lst_btn.setCurrentRow(0)
        if self.web_srv is not None:
            self.lbl_wurl.setText("http://%s:%d/lite" % (webserve.lan_ip(), self.web_port))
        else:
            self.lbl_wurl.setText("（网页端没开：点右上角「网页端」）")

    def _pick_glyph(self, item, opened):
        if item is None or item.data(0, Qt.UserRole):
            return
        t = item.text(0)
        if t:
            item.setText(0, ("▾" if opened else "▸") + t[1:])

    def fill_pick(self, sel):
        """「全部字段」：按 11 个分类铺开，分类行能展开/收起，叶子勾上=加到这一页"""
        t = self.tree_pick
        if t is None:
            return
        opened = {}
        for i in range(t.topLevelItemCount()):
            it = t.topLevelItem(i)
            opened[str(it.data(0, Qt.UserRole + 1) or "")] = it.isExpanded()
        sel = list(sel or [])
        t.blockSignals(True)
        t.clear()
        counts = {}
        for k in sel:
            ent = studio.FIELD_MAP.get(k)
            if ent:
                counts[ent[1]] = counts.get(ent[1], 0) + 1
        last = None
        par = None
        for key, label, grp, _fn in studio.FIELDS:
            if grp != last:
                n = sum(1 for _k, _l, _g, _f in studio.FIELDS if _g == grp)
                got = counts.get(grp, 0)
                txt = "▾ %s（%d）%s" % (grp, n, (" · 已选 %d" % got) if got else "")
                par = QTreeWidgetItem([txt])
                par.setFlags(Qt.ItemIsEnabled)
                f = par.font(0)
                f.setBold(True)
                par.setFont(0, f)
                par.setForeground(0, QColor("#4fd1c5"))
                par.setData(0, Qt.UserRole + 1, grp)
                par.setToolTip(0, "点一下展开 / 收起这一分类")
                t.addTopLevelItem(par)
                par.setExpanded(opened.get(grp, bool(got)))
                last = grp
            it = QTreeWidgetItem([label])
            it.setData(0, Qt.UserRole, key)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Checked if key in sel else Qt.Unchecked)
            it.setForeground(0, QColor("#00eebc") if key in sel else QColor("#dbe6f2"))
            par.addChild(it)
        t.blockSignals(False)

    def on_pick_click(self, item, _col):
        if item is not None and item.childCount() and not item.data(0, Qt.UserRole):
            item.setExpanded(not item.isExpanded())

    def on_pick_item(self, item, _col):
        key = str(item.data(0, Qt.UserRole) or "")
        if not key:
            return
        p = self.web_page()
        if not p:
            return
        show = [k for k in (p.get("show") or []) if k != key]
        if item.checkState(0) == Qt.Checked:
            if len(show) >= 8:
                self.tree_pick.blockSignals(True)
                item.setCheckState(0, Qt.Unchecked)
                self.tree_pick.blockSignals(False)
                self.lbl_show.setText("已选 8 / 8（满了，想换先取消一个）")
                return
            show.append(key)
        p["show"] = show
        self.save_cfg()
        self.web_tab_refresh()

    def _btn_glyph(self, item, opened):
        if item is None or item.data(0, Qt.UserRole):
            return
        t = item.text(0)
        if t:
            item.setText(0, ("▾" if opened else "▸") + t[1:])

    def fill_btn_pick(self, sel):
        """「全部动作」：按 10 个分类铺开（起落架/飞行/IFCS/电力护盾/武器/灯光/舱门/量子/扫描通信/其它）"""
        t = self.tree_btn
        if t is None:
            return
        opened = {}
        for i in range(t.topLevelItemCount()):
            it = t.topLevelItem(i)
            opened[str(it.data(0, Qt.UserRole + 1) or "")] = it.isExpanded()
        sel = list(sel or [])
        acts = sc_actions.merge(self._actions.get("actions") or [])
        buckets = {}
        order = [g for g, _k in ACT_GROUPS] + ["其它"]
        for a in acts:
            nm = a.get("n") if isinstance(a, dict) else str(a)
            if not nm:
                continue
            lab = sc_actions.label_of(nm)
            g = act_group(nm, lab)
            buckets.setdefault(g, []).append((nm, lab))
        t.blockSignals(True)
        t.clear()
        for g in order:
            items = buckets.get(g) or []
            if not items:
                continue
            got = sum(1 for nm, _l in items if nm in sel)
            par = QTreeWidgetItem(["▾ %s（%d）%s" % (g, len(items), (" · 已选 %d" % got) if got else "")])
            par.setFlags(Qt.ItemIsEnabled)
            f = par.font(0)
            f.setBold(True)
            par.setFont(0, f)
            par.setForeground(0, QColor("#4fd1c5"))
            par.setData(0, Qt.UserRole + 1, g)
            par.setToolTip(0, "点一下展开 / 收起这一分类")
            t.addTopLevelItem(par)
            par.setExpanded(opened.get(g, bool(got)))
            for nm, lab in items:
                it = QTreeWidgetItem(["%s   (%s)" % (lab, nm)])
                it.setData(0, Qt.UserRole, nm)
                it.setToolTip(0, nm)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Checked if nm in sel else Qt.Unchecked)
                it.setForeground(0, QColor("#00eebc") if nm in sel else QColor("#dbe6f2"))
                par.addChild(it)
        t.blockSignals(False)

    def on_btn_pick_click(self, item, _col):
        if item is not None and item.childCount() and not item.data(0, Qt.UserRole):
            item.setExpanded(not item.isExpanded())

    def on_btn_pick_item(self, item, _col):
        nm = str(item.data(0, Qt.UserRole) or "")
        if not nm:
            return
        p = self.web_page()
        if not p:
            return
        btns = [b for b in (p.get("btns") or []) if b.get("n") != nm]
        if item.checkState(0) == Qt.Checked:
            if len(btns) >= 12:
                self.tree_btn.blockSignals(True)
                item.setCheckState(0, Qt.Unchecked)
                self.tree_btn.blockSignals(False)
                self.lbl_btn.setText("已选 12 / 12（满了，想换先取消一个）")
                return
            btns.append({"n": nm, "l": sc_actions.label_of(nm)[:16]})
        p["btns"] = btns
        self.save_cfg()
        self.web_tab_refresh()

    # ---- 网页页：选中 / 改名改条件 / 排序 / 复制 / 新增 / 删除
    def on_web_page_select(self, row):
        if row < 0:
            return
        self.wsel = row
        self.web_tab_refresh()

    def on_web_page_edit(self, *_a):
        p = self.web_page()
        if not p:
            return
        p["name"] = (self.e_wname.text().strip() or "网页")[:12]
        i = self.cb_wcond.currentIndex()
        if 0 <= i < len(studio.CONDS):
            p["cond"] = studio.CONDS[i][0]
            self.sp_wthr.setEnabled(bool(studio.CONDS[i][2]))
        p["thr"] = float(self.sp_wthr.value())
        if 0 <= self.wsel < self.wlst.count():
            self.wlst.blockSignals(True)
            self.wlst.item(self.wsel).setText(self.web_page_label(self.wsel, p))
            self.wlst.blockSignals(False)
        self._save_timer.start(300)

    def web_page_move(self, d):
        pgs = self.web_pages()
        i, j = self.wsel, self.wsel + d
        if not (0 <= i < len(pgs) and 0 <= j < len(pgs)):
            return
        pgs.insert(j, pgs.pop(i))
        self.wsel = j
        self.save_cfg()
        self.web_tab_refresh()

    def web_page_dup(self):
        pgs = self.web_pages()
        if not (0 <= self.wsel < len(pgs)):
            return
        p = copy.deepcopy(pgs[self.wsel])
        p["name"] = ((p.get("name") or "网页") + "2")[:12]
        pgs.insert(self.wsel + 1, p)
        self.wsel += 1
        self.save_cfg()
        self.web_tab_refresh()

    def web_page_new(self):
        pgs = self.web_pages()
        pgs.append({"name": "网页 %d" % (len(pgs) + 1), "cond": "", "thr": 0,
                    "show": ["speed", "alt", "shield", "hull"], "btns": []})
        self.wsel = len(pgs) - 1
        self.save_cfg()
        self.web_tab_refresh()

    def web_page_del(self):
        pgs = self.web_pages()
        if len(pgs) <= 1:
            self.status("网页至少要留一页")
            return
        pgs.pop(self.wsel)
        self.wsel = max(0, self.wsel - 1)
        self.web_conf()["pin"] = -1
        self.save_cfg()
        self.web_tab_refresh()

    def web_pin_this(self):
        c = self.web_conf()
        c["pin"] = int(self.wsel)
        self.save_cfg()
        self.web_tab_refresh()

    def web_unpin(self):
        self.web_conf()["pin"] = -1
        self.save_cfg()
        self.web_tab_refresh()

    def _meta_acts(self):
        try:
            return [a.get("n") for a in (self._web_meta().get("acts") or [])]
        except Exception:      # noqa: BLE001
            return []

    def filter_web_show(self, text):
        t = (text or "").strip().lower()
        for i in range(self.lst_show.count()):
            it = self.lst_show.item(i)
            hit = (not t) or (t in it.text().lower()) or (t in str(it.data(Qt.UserRole)).lower())
            it.setHidden(not hit)
        # 「全部字段」那棵树也一起过滤：命中的分类自动展开，没命中的分类先收起
        tr = getattr(self, "tree_pick", None)
        if tr is None:
            return
        for i in range(tr.topLevelItemCount()):
            grp = tr.topLevelItem(i)
            gname = grp.text(0).replace("▾", "").replace("▸", "").split("（")[0].strip()
            shown = 0
            for j in range(grp.childCount()):
                ch = grp.child(j)
                key = str(ch.data(0, Qt.UserRole) or "")
                hit = (not t) or (t in ch.text(0).lower()) or (t in key.lower()) or (t in gname.lower())
                ch.setHidden(not hit)
                shown += 1 if hit else 0
            grp.setHidden(shown == 0)
            if t and shown:
                grp.setExpanded(True)

    def filter_web_btn(self, text):
        t = (text or "").strip().lower()
        for i in range(self.lst_btn.count()):
            it = self.lst_btn.item(i)
            hit = (not t) or (t in it.text().lower()) or (t in str(it.data(Qt.UserRole)).lower())
            it.setHidden(not hit)
        tr = getattr(self, "tree_btn", None)
        if tr is None:
            return
        for i in range(tr.topLevelItemCount()):
            grp = tr.topLevelItem(i)
            gname = grp.text(0).replace("▾", "").replace("▸", "").split("（")[0].strip()
            shown = 0
            for j in range(grp.childCount()):
                ch = grp.child(j)
                key = str(ch.data(0, Qt.UserRole) or "")
                hit = (not t) or (t in ch.text(0).lower()) or (t in key.lower()) or (t in gname.lower())
                ch.setHidden(not hit)
                shown += 1 if hit else 0
            grp.setHidden(shown == 0)
            if t and shown:
                grp.setExpanded(True)

    def on_web_show_item(self, it):
        p = self.web_page()
        key = str(it.data(Qt.UserRole) or "")
        if not p or not key:
            return
        show = [k for k in (p.get("show") or []) if k != key]
        if it.checkState() == Qt.Checked:
            if len(show) >= 8:
                it.setCheckState(Qt.Unchecked)      # 满了，自动弹回并提示
                self.lbl_show.setText("已选 8 / 8（满了：先取消一个再选）")
                return
            show.append(key)
        p["show"] = show
        self.save_cfg()
        self.web_tab_refresh()

    def on_web_btn_item(self, it):
        p = self.web_page()
        nm = str(it.data(Qt.UserRole) or "")
        if not p or not nm:
            return
        btns = [b for b in (p.get("btns") or []) if b.get("n") != nm]
        if it.checkState() == Qt.Checked:
            if len(btns) >= 12:
                it.setCheckState(Qt.Unchecked)
                self.lbl_btn.setText("已选 12 / 12（满了：先取消一个再选）")
                return
            btns.append({"n": nm, "l": sc_actions.label_of(nm)[:16]})
        p["btns"] = btns
        self.save_cfg()
        self.web_tab_refresh()

    def web_show_move(self, d):
        """调这一页里已选字段的顺序 = 调平板上卡片的位置"""
        it = self.lst_show.currentItem()
        if it is None:
            self.lbl_show.setText("先点一下要挪的那一行，再按 ↑ / ↓")
            return
        key = str(it.data(Qt.UserRole) or "")
        p = self.web_page()
        if not p:
            return
        show = list(p.get("show") or [])
        if key not in show:
            return
        i = show.index(key)
        j = max(0, min(len(show) - 1, i + d))
        if i == j:
            return
        show[i], show[j] = show[j], show[i]
        p["show"] = show
        self.save_cfg()
        self.web_tab_refresh()
        for k in range(self.lst_show.count()):
            if str(self.lst_show.item(k).data(Qt.UserRole)) == key:
                self.lst_show.setCurrentRow(k)
                break

    def web_btn_move(self, d):
        it = self.lst_btn.currentItem()
        if it is None:
            self.lbl_btn.setText("先点一下要挪的那一行，再按 ↑ / ↓")
            return
        nm = str(it.data(Qt.UserRole) or "")
        p = self.web_page()
        if not p:
            return
        btns = list(p.get("btns") or [])
        names = [b.get("n") for b in btns]
        if nm not in names:
            return
        i = names.index(nm)
        j = max(0, min(len(btns) - 1, i + d))
        if i == j:
            return
        btns[i], btns[j] = btns[j], btns[i]
        p["btns"] = btns
        self.save_cfg()
        self.web_tab_refresh()
        for k in range(self.lst_btn.count()):
            if str(self.lst_btn.item(k).data(Qt.UserRole)) == nm:
                self.lst_btn.setCurrentRow(k)
                break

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

        self.btn_web = QPushButton("网页端")
        self.btn_web.setCheckable(True)
        self.btn_web.setToolTip("给手机 / 平板浏览器用的座舱页，点了会显示局域网地址")
        self.btn_web.toggled.connect(self.toggle_web)
        r2.addWidget(self.btn_web)
        self.lbl_web = QLabel("")
        self.lbl_web.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_web.setStyleSheet("color:#4fd1c5")
        r2.addWidget(self.lbl_web)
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
        hb = QHBoxLayout()
        hb.setSpacing(4)
        b = QPushButton("展开全部")
        b.setFixedHeight(22)
        b.clicked.connect(lambda: self.set_all_groups(True))
        hb.addWidget(b)
        b = QPushButton("收起全部")
        b.setFixedHeight(22)
        b.clicked.connect(lambda: self.set_all_groups(False))
        hb.addWidget(b)
        v.addLayout(hb)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["字段", "值"])
        self.tree.setRootIsDecorated(True)      # 显示分类前面的展开箭头
        self.tree.setIndentation(12)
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
        self.tree.itemExpanded.connect(lambda it: self._grp_glyph(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._grp_glyph(it, False))
        v.addWidget(self.tree)

        self.field_items = {}
        grp_item = None
        last = None
        for key, label, grp, _fn in studio.FIELDS:
            if grp != last:
                n = sum(1 for _k, _l, _g, _f in studio.FIELDS if _g == grp)
                grp_item = QTreeWidgetItem(["▾ %s（%d）" % (grp, n), ""])
                grp_item.setFlags(Qt.ItemIsEnabled)
                f = grp_item.font(0)
                f.setBold(True)
                grp_item.setFont(0, f)
                grp_item.setForeground(0, QColor("#4fd1c5"))
                grp_item.setToolTip(0, "点一下展开 / 收起这一分类")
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
                gname = grp.text(0).replace("▾", "").replace("▸", "").split("（")[0].strip()
                hit = (not t) or (t in ch.text(0).lower()) or (t in key.lower()) \
                    or (t in gname.lower())
                ch.setHidden(not hit)
                shown += 1 if hit else 0
            grp.setHidden(shown == 0)
            if t and shown:
                grp.setExpanded(True)

    def _build_editor(self):
        """「页面编排」页签 = 左边编排表单 + 右边 128×64 预览（预览不再占主界面一整栏）"""
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(self._build_editor_form(), 1)
        h.addWidget(self._build_preview(), 0)
        return w

    def _build_editor_form(self):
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
        b_pin = QPushButton("上屏")
        b_pin.setFixedWidth(56)
        b_pin.setToolTip("让板子和平板都固定显示选中的这页（等于勾「锁屏」）")
        b_pin.clicked.connect(self.pin_this)
        hm.addWidget(b_pin)
        b_auto = QPushButton("自动")
        b_auto.setFixedWidth(56)
        b_auto.setToolTip("交回状态机：按切页条件自己跳（取消锁屏）")
        b_auto.clicked.connect(self.unpin_now)
        hm.addWidget(b_auto)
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
        self.chk_pin = QCheckBox("锁屏（不自动切页）")
        self.chk_pin.setToolTip("勾上：不管玩家什么状态，都往板子推选中的这一页（调版式用）")
        hp.addWidget(self.chk_pin)
        hp.addStretch(1)
        v.addLayout(hp)

        tip = QLabel("不勾锁屏时按玩家状态自动切页（条件写在「页面编排」里），\n"
                     "上面改任何一个字都会立刻重绘，点「下发到屏幕」才开始往板子推。")
        tip.setObjectName("dim")
        tip.setWordWrap(True)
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

    def do_live(self, auto=False):
        pw = self.e_pw.text().strip()
        if not pw:
            self.live_status = "没有口令，连不上游戏（Options > Comms 里复制）"
            self.badge.setText(" 缺口令 ")
            self.badge.setStyleSheet("background:#1a150f;color:#f0a03c;border:1px solid #4d3a2a;")
            if not auto:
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

    # ---------------- 移动端网页（手机 / 平板）
    #  注意：网页有自己的一套页（web.pages），和 ESP 屏幕那套 page 完全分开，
    #  锚点：ESP 页在「页面编排」页签、cfg["pages"]；网页页在「网页端」页签、cfg["web"]["pages"]。
    def web_conf(self):
        """网页端的配置（存在 ui_config.json 的 web 段）：自己的多页 + 每页的卡片/按钮"""
        c = studio.CFG.get("web")
        if not isinstance(c, dict):
            c = {}
        show0 = [k for k in (c.get("show") or []) if isinstance(k, str) and k in studio.FIELD_MAP][:8]
        if not show0:
            show0 = ["speed", "alt", "shield", "hull", "h_fuel", "qt"]
        btns0 = [b for b in (c.get("btns") or []) if isinstance(b, dict) and b.get("n")][:12]
        pgs = c.get("pages")
        if not isinstance(pgs, list) or not pgs:          # 老配置：把原来那套当成第 1 页
            pgs = [{"name": "网页 1", "cond": "", "thr": 0,
                    "show": list(show0), "btns": list(btns0)}]
            c["pages"] = pgs
        # 就地规范（同一批 dict 原地改，页里的勾选/顺序改完立刻就是最终值）
        keep = []
        for p in pgs:
            if not isinstance(p, dict):
                continue
            p["name"] = str(p.get("name") or ("网页 %d" % (len(keep) + 1)))[:12]
            cond = str(p.get("cond") or "")
            p["cond"] = cond if cond in studio.COND_MAP else ""
            try:
                p["thr"] = float(p.get("thr") or 0)
            except (TypeError, ValueError):
                p["thr"] = 0.0
            p["show"] = [k for k in (p.get("show") or [])
                         if isinstance(k, str) and k in studio.FIELD_MAP][:8]
            bs = []
            for b in (p.get("btns") or [])[:12]:
                if isinstance(b, dict) and b.get("n"):
                    bs.append({"n": str(b["n"]), "l": str(b.get("l") or b["n"])[:16]})
            p["btns"] = bs
            keep.append(p)
        if not keep:
            keep = [{"name": "网页 1", "cond": "", "thr": 0,
                     "show": list(show0), "btns": list(btns0)}]
        c["pages"] = keep
        pgs = keep
        try:
            c["pin"] = int(c.get("pin", -1) if c.get("pin") is not None else -1)
        except (TypeError, ValueError):
            c["pin"] = -1
        if not (0 <= c["pin"] < len(pgs)):
            c["pin"] = -1
        c["show"] = list(pgs[0]["show"])                  # 兼容旧字段：跟着第 1 页
        c["btns"] = list(pgs[0]["btns"])
        studio.CFG["web"] = c
        return c

    def web_pages(self):
        return self.web_conf().get("pages") or []

    def web_page(self, i=None):
        ps = self.web_pages()
        if not ps:
            return None
        if i is None:
            i = getattr(self, "wsel", 0)
        return ps[max(0, min(len(ps) - 1, int(i)))]

    def web_pin_index(self):
        """平板锁在第几页：-1 = 自动。注意 0 是合法页号，不能用 `or -1`"""
        v = self.web_conf().get("pin")
        try:
            i = int(v)
        except (TypeError, ValueError):
            return -1
        return i if 0 <= i < len(self.web_pages()) else -1

    def web_live(self, d):
        """网页页按自己的切页条件判：从上到下，先命中先显示（和 ESP 那套互不影响）"""
        ps = self.web_pages()
        if not ps:
            return 0, ""
        pin = int(self.web_conf().get("pin", -1) if self.web_conf().get("pin") is not None else -1)
        if 0 <= pin < len(ps):
            return pin, "锁页"
        for i, p in enumerate(ps):
            ent = studio.COND_MAP.get(p.get("cond") or "")
            hit = False
            if ent:
                try:
                    hit = bool(ent[2](d, float(p.get("thr") or 0)))
                except Exception:      # noqa: BLE001  条件函数遇到空数据别把界面拖死
                    hit = False
            if hit:
                return i, (ent[0] if ent else "")
        return 0, "没命中任何条件（兜底页）"

    def toggle_web(self, on):
        if on:
            try:
                self.web_srv = webserve.start(self.web_port)
            except OSError as e:
                self.btn_web.setChecked(False)
                QMessageBox.warning(self, "网页端起不来",
                                    "端口 %d 被占用或没权限：%s\n换一个端口可以先关掉别的程序。" % (self.web_port, e))
                return
            webserve.state_source(lambda: self._web_state,
                                  lambda: self._web_frame,
                                  self._web_meta)
            self.web_conf()
            ip = webserve.lan_ip()
            self.lbl_web.setText("移动端 %s:%d/lite" % (ip, self.web_port))
            self.lbl_web.setToolTip("http://%s:%d/lite" % (ip, self.web_port))
            self.btn_web.setText("关网页端")
            studio.CFG["web_port"] = self.web_port
            self.save_cfg()
            self.actions_refresh(force=True)
        else:
            try:
                if self.web_srv is not None:
                    self.web_srv.shutdown()
                    self.web_srv.server_close()
            except Exception:      # noqa: BLE001
                pass
            self.web_srv = None
            webserve.state_source(None, None, None)
            self.lbl_web.setText("")
            self.btn_web.setText("网页端")

    def _web_meta(self):
        """网页编辑面板要的东西：138 个字段名 + 游戏能触发的动作 + 当前配置"""
        wc = self.web_conf()
        wps = wc.get("pages") or []
        w0 = self.web_page() or {"show": [], "btns": []}
        live = self._actions.get("actions") or []
        return {
            "fld": [[k, label, grp] for k, label, grp, _fn in studio.FIELDS],
            "conds": [[k, label, 1 if need else 0] for k, label, need, _fn in studio.CONDS],
            "web": {"show": list(w0.get("show") or []),
                    "btns": list(w0.get("btns") or []),
                    "i": int(getattr(self, "wsel", 0)), "n": len(wps),
                    "name": w0.get("name") or "",
                    "pages": [(p.get("name") or ("网页%d" % (i + 1)))
                              for i, p in enumerate(wps)]},
            "acts": sc_actions.merge(live),
            "actsLive": len(live),
            "actsErr": self._actions.get("err") or "",
            "pgs": [{"name": p.get("name") or ("页%d" % (i + 1)),
                     "cond": p.get("cond") or "",
                     "thr": float(p.get("thr") or 0),
                     "free": 1 if studio.is_free(p) else 0}
                    for i, p in enumerate(self.pages())],
        }

    # ---- 游戏动作：列表 + 触发（都丢到线程里，别卡界面）
    def actions_refresh(self, force=False):
        if self._actions_busy:
            return
        if not force and time.monotonic() - self._actions_at < 30:
            return
        self._actions_busy = True

        def run():
            try:
                r = bridge.list_actions(self.e_addr.text().strip() or "127.0.0.1:2942",
                                        self.e_pw.text())
            except Exception as e:      # noqa: BLE001
                r = {"ok": False, "err": str(e), "actions": []}
            self._actions = r
            self._actions_at = time.monotonic()
            self._actions_busy = False

        threading.Thread(target=run, daemon=True).start()

    def _qt_block(self):
        """量子跃迁前置检查：返回挡住的理由，空串表示可以发"""
        v = self._vals or {}
        qt = str(v.get("qt") or "")
        if qt in ("校准", "跃迁"):      # 已经在跳：放行，用来取消
            return ""
        miss = []
        if str(v.get("mode") or "") != "NAV":
            miss.append("现在是 %s 模式，量子只能在 NAV 模式起跳" % (v.get("mode") or "未知"))
        dest = str(v.get("qt_dest") or "")
        if dest in ("", "--", "未指定", "无"):
            miss.append("还没选量子目标（先在星图里点一个目的地）")
        cal = str(v.get("qt_calib") or "0").replace("%", "").strip()
        try:
            calv = float(cal or 0)
        except ValueError:
            calv = 0.0
        if calv < 99.5:
            miss.append("量子校准只有 %d%%（等它到 100%%，或重新选目标加速校准）" % int(calv))
        if not miss:
            return ""
        return "没能起跳 —— " + "；".join(miss)

    def game_trigger(self, name, hold_ms=0):
        lab = sc_actions.label_of(name)
        # 量子跃迁有前置条件：不满足时游戏只回 OK 什么也不做，这里先挡住并说清楚
        if name == "v_toggle_qdrive_engagement":
            why = self._qt_block()
            if why:
                self._act_res = {"ok": 0, "pend": 0, "n": name, "l": lab,
                                 "msg": "%s：%s" % (lab, why), "at": time.time()}
                self.actions_refresh()
                return
        self._act_res = {"ok": 1, "pend": 1,
                         "n": name, "l": lab,
                         "msg": "%s：已发送，等游戏回执…" % lab,
                         "at": time.time()}
        # 记下「应该变成什么」，机械动作期间灯一直闪，真变过来才停
        try:
            f, want = sc_actions.want_of(name, self._vals)
            if f:
                self._pend[name] = {"f": f, "want": want,
                                    "before": sc_actions._norm(self._vals.get(f)),
                                    "t": time.time()}
        except Exception:      # noqa: BLE001
            pass
        self.actions_refresh()

        def run():
            r = bridge.trigger_action(self.e_addr.text().strip() or "127.0.0.1:2942",
                                      self.e_pw.text(), name, hold_ms)
            try:
                # 游戏不给字段的动作（手电 / ATC / 扫描 Ping…）在本地记一笔开/关，
                # 按钮就能一直显示「当前：开/关」，而不是点完又回到灰点
                sc_actions.note_result(name, bool(r.get("ok")))
            except Exception:      # noqa: BLE001
                pass
            self._act_res = {"ok": 1 if r.get("ok") else 0, "pend": 0,
                             "n": name, "l": lab,
                             "msg": "%s：%s" % (lab, r.get("msg") or "?"),
                             "at": time.time()}

        threading.Thread(target=run, daemon=True).start()

    def web_cmd(self, c):
        """网页端发来的指令（在 GUI 线程里执行）"""
        a = str(c.get("a") or "")
        if a == "page":
            self.web_goto(int(c.get("i") or 0))
        elif a == "pin":
            self.chk_pin.setChecked(bool(c.get("v")))
        elif a == "hz":
            self.sp_hz.setValue(max(2, min(30, int(c.get("v") or 10))))
        elif a == "dwell":
            self.sp_dwell.setValue(max(0, min(10000, int(c.get("v") or 1800))))
        elif a == "game":
            self.game_trigger(str(c.get("n") or ""), int(c.get("h") or 0))
        elif a == "actlist":
            self.actions_refresh(force=True)
        elif a == "cfg":
            p = self.web_page()          # 只改当前选中的这一「网页页」
            if p is None:
                return
            show = c.get("show")
            if isinstance(show, list):
                p["show"] = [k for k in show if k in studio.FIELD_MAP][:8]
            btns = c.get("btns")
            if isinstance(btns, list):
                out = []
                for b in btns[:12]:
                    if isinstance(b, dict) and b.get("n"):
                        out.append({"n": str(b["n"]), "l": str(b.get("l") or b["n"])[:16]})
                p["btns"] = out
            self.save_cfg()
            self._web_state = dict(self._web_state or {})
        elif a == "pg":
            self.web_pg(c)

    def web_pg(self, c):
        """网页端「页面」区发来的指令：选页 / 改名 / 改条件 / 排序 / 复制 / 删除"""
        op = str(c.get("op") or "")
        ps = self.pages()
        try:
            i = int(c.get("i") or 0)
        except (TypeError, ValueError):
            i = 0
        if not ps:
            return
        i = max(0, min(len(ps) - 1, i))
        if op == "sel":
            self.web_goto(i)
            return
        if op == "set":                       # 一次把页名 + 切页条件 + 阈值都存下
            p = ps[i]
            nm = str(c.get("name") or "").strip()
            if nm:
                p["name"] = nm[:12]
            k = str(c.get("cond") or "")
            if k in studio.COND_MAP:
                p["cond"] = k
            try:
                p["thr"] = float(c.get("thr") or 0)
            except (TypeError, ValueError):
                pass
            self.sel = i
            self.refresh_list()
            self.load_form()
        elif op == "move":
            d = -1 if str(c.get("d") or "") in ("-1", "u") else 1
            j = i + d
            if 0 <= j < len(ps):
                ps.insert(j, ps.pop(i))
                self.sel = j
                self.refresh_list()
                self.load_form()
        elif op == "add":                     # 复制这一页（els 深拷贝），插在后面
            p = copy.deepcopy(ps[i])
            p["name"] = ((p.get("name") or "页") + "2")[:12]
            ps.insert(i + 1, p)
            self.sel = i + 1
            self.refresh_list()
            self.load_form()
        elif op == "del":
            if len(ps) > 1:
                ps.pop(i)
                self.sel = max(0, min(i, len(ps) - 1))
                self.refresh_list()
                self.load_form()
        else:
            return
        self._preview_key = None
        self._save_timer.start(300)

    def web_goto(self, i):
        """网页上点了某页：列表选中 + 顺手锁页，让板子立刻切过去"""
        ps = self.pages()
        if not ps:
            return
        i = max(0, min(len(ps) - 1, int(i)))
        if self.lst.currentRow() != i:
            self.lst.setCurrentRow(i)      # 会触发 on_select
        else:
            self.on_select(i)
        if not self.chk_pin.isChecked():
            self.chk_pin.setChecked(True)

    def _web_payload(self, d, stale, age, pages, idx, live_page, vals=None,
                     wpw=None, widx=0, wwhy=""):
        """网页端那份 JSON：字段显示值 + 网页自己那一页的配置 + 上一次动作结果

        注意：8 张卡片 / 12 个按钮 / 页头第几页，全部来自「网页页」（wpw），
        和 ESP32 屏幕那套 pages / live_page 完全无关。
        """
        v = dict(vals or self._vals or {})
        wps = self.web_pages()
        wpw = wpw or {"show": [], "btns": []}
        wsh = list(wpw.get("show") or [])
        wbt = [b for b in (wpw.get("btns") or []) if b.get("n")]
        if self.source == "mock":
            src = "演示数据"
        elif d is None or (age or 0) > 3000:
            src = "等待游戏"
        else:
            src = "游戏数据"
        return {
            "ok": 1 if d is not None else 0,
            "age": age,
            "stale": 1 if stale else 0,
            "src": src,
            "srcmsg": self.live_status or "",
            "lock": 1 if self.chk_pin.isChecked() else 0,
            "hz": int(self.sp_hz.value()),
            "dwell": int(self.sp_dwell.value()),
            # ESP32 屏幕那套（给桌面预览 / OLED 用，网页不再看这个）
            "pages": [(p.get("name") or ("页%d" % (i + 1))) for i, p in enumerate(pages)],
            "pg": {"i": idx, "n": len(pages), "name": live_page.get("name") or "",
                   "why": studio.PG.get("why") or ""},
            "v": v,
            # 网页自己那套
            "web": {"show": wsh, "btns": wbt,
                    "i": int(widx), "n": len(wps),
                    "name": wpw.get("name") or "",
                    "why": str(wwhy or ""),
                    "pages": [(p.get("name") or ("网页%d" % (i + 1)))
                              for i, p in enumerate(wps)]},
            "bs": dict((b.get("n"), sc_actions.state_of_x(b.get("n"), v)[0]) for b in wbt),
            "bl": dict((b.get("n"), 1) for b in wbt
                       if (sc_actions.state_of_x(b.get("n"), v)[1]
                           or b.get("n") in self._pend)),
            "act": self._act_res,
        }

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

    def _grp_glyph(self, item, opened):
        """分类行的箭头跟着展开状态变（▾ 展开 / ▸ 收起）"""
        if item is None or item.data(0, Qt.UserRole):
            return
        t = item.text(0)
        if not t:
            return
        item.setText(0, ("▾" if opened else "▸") + t[1:])

    def set_all_groups(self, opened):
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            it.setExpanded(bool(opened))

    def on_field_click(self, item, _col):
        key = item.data(0, Qt.UserRole)
        if not key:
            if item is not None and item.childCount():     # 点分类行 = 展开/收起
                item.setExpanded(not item.isExpanded())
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
    def pin_this(self):
        """把选中的这页钉到屏上（锁屏）"""
        ps = self.pages()
        if not (0 <= self.sel < len(ps)):
            return
        self.chk_pin.setChecked(True)
        self._preview_key = None
        self.status("已锁页：板子固定显示第 %d 页「%s」，点「自动」交回状态机"
                    % (self.sel + 1, ps[self.sel].get("name") or "页"))

    def unpin_now(self):
        """取消锁屏，按切页条件自动跳"""
        self.chk_pin.setChecked(False)
        self._preview_key = None
        self.status("自动切页：板子按切页条件自己跳（从上到下，先命中先显示）")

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
            self.lbl_screen.setPixmap(self.screen.pixmap(img, rect, self.lbl_screen.devicePixelRatioF()))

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

        # 动作进行中的跟踪：真变到目标值就收工，超 30 秒也不再闪
        if self._pend:
            now_m = time.time()
            for nm in list(self._pend.keys()):
                p = self._pend[nm]
                raw = sc_actions._norm(vals.get(p["f"]))
                mid = bool(raw and "中" in raw
                           and raw not in sc_actions._ON and raw not in sc_actions._OFF)
                if p["want"] is None:
                    done = raw != p["before"]
                elif isinstance(p["want"], str):
                    done = raw == p["want"]
                else:
                    done = sc_actions.state_of(nm, vals) == p["want"]
                if (not done) and not p.get("warned") and (now_m - p["t"] > 3.0):
                    p["warned"] = 1
                    if self._act_res.get("n") == nm and self._act_res.get("ok"):
                        self._act_res = dict(self._act_res, msg=str(self._act_res.get("msg") or "")
                                             + "（3 秒了状态还没变：前置条件可能没满足）")
                if (done and not mid) or (now_m - p["t"] > 30):
                    self._pend.pop(nm, None)

        # ---- 网页端：每 0.3 秒做一份快照（移动端那边 450ms 拉一次），顺手收它发来的指令
        if self.tabs.currentIndex() == 1 and self._actions_at != self._web_tab_at:
            self._web_tab_at = self._actions_at
            nac = len(sc_actions.merge(self._actions.get("actions") or []))
            if nac != getattr(self, "_web_acts_n", -1):   # 清单条数变了才重铺，免得滚动位置乱跳
                self._web_acts_n = nac
                self.web_tab_refresh()
        if self.web_srv is not None:
            if time.monotonic() - self._web_t >= 0.3:
                self._web_t = time.monotonic()
                pin = self.chk_pin.isChecked()
                wi = self.sel if pin else idx
                wp = pages[wi] if 0 <= wi < len(pages) else live_page
                widx, wwhy = self.web_live(d)          # 网页页按它自己的条件跳
                self._wp_idx, self._wp_why = widx, wwhy
                wps = self.web_pages()
                wpw = wps[widx] if 0 <= widx < len(wps) else {"show": [], "btns": []}
                self._web_state = self._web_payload(d, stale, age, pages, wi, wp, vals,
                                                    wpw, widx, wwhy)
            if self.source == "live":
                self.actions_refresh()          # 动作清单 30 秒自己刷一次
            for _c in webserve.take():
                try:
                    self.web_cmd(_c)
                except Exception:      # noqa: BLE001  网页乱传参数不能打断 tick
                    pass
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


def _crash_log(exc, val, tb):
    """任何没被接住的异常都写进 %TEMP%\\sc_crash.txt，方便查闪退原因"""
    import traceback as _tb
    import datetime as _dt
    try:
        import os as _os
        p = _os.path.join(_os.environ.get("TEMP") or ".", "sc_crash.txt")
        with open(p, "a", encoding="utf-8") as f:
            f.write("==== %s\n" % _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            _tb.print_exception(exc, val, tb, file=f)
    except Exception:      # noqa: BLE001
        pass
    _tb.print_exception(exc, val, tb)


def main():
    sys.excepthook = _crash_log
    try:                   # 原生崩溃（段错误/访问违例）也会留一份栈
        import faulthandler as _fh
        _fh.enable(open(os.path.join(os.environ.get("TEMP") or ".", "sc_fatal.txt"), "a",
                        encoding="utf-8"), all_threads=True)
    except Exception:      # noqa: BLE001
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="强制用演示数据启动")
    ap.add_argument("--live", action="store_true", help="启动就尝试连游戏")
    ap.add_argument("--web", action="store_true", help="启动就把网页端也开起来（手机 / 平板用）")
    a, _ = ap.parse_known_args()

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    app.setApplicationName("SC 遥测上位机")
    ico = os.path.join(studio.BUNDLE, "icon256.png")
    if os.path.exists(ico):
        app.setWindowIcon(QIcon(ico))

    w = App(start_live=(not a.mock))
    w.show()
    if a.web and not a.mock:
        QTimer.singleShot(1500, lambda: w.do_live(auto=True))   # 网页端必须连真游戏，否则灯永远不动
    if a.web:
        QTimer.singleShot(800, lambda: w.btn_web.setChecked(True))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main() or 0)
